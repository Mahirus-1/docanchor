#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""run_case.py - the two commands the agent actually runs.

  prep      input/case.json -> work/docmodel.json + work/evidence.md + work/brief.md
  finalize  work/notes.json -> verified notes + /app/output/result.json (+ notes.md)

Why a wrapper instead of "just read the PDF"
--------------------------------------------
The runtime contract is fixed (case.json in, result.json out) but the *shape* of
case.json is set by the organiser, not by us. This wrapper reads whatever contract
the case declares, and binds the note bundle onto those field names instead of
assuming one schema. Unmapped fields are reported, never silently dropped.

Exit codes: 0 ok / 1 partially done (see summary) / 2 unreadable input / 3 usage.
"""
import argparse
import datetime as _dt
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

# contract field name -> canonical note block. Matched after normalisation, on
# substrings, longest key first, so "章节摘要" hits section_summaries before "摘要".
SYNONYMS = {
    "paper_card": ["paper_card", "papercard", "card", "论文卡片", "论文卡", "文章卡片", "基本信息"],
    "section_notes": ["section_summar", "sectionsummar", "chapter_summar", "章节摘要",
                          "章节总结", "章节概括", "分节摘要", "逐节", "section_notes"],
    "knowledge_points": ["knowledge_point", "key_point", "concept", "术语", "知识点", "概念表",
                         "关键概念", "knowledge"],
    "evidence_index": ["evidence", "anchor", "citation", "source", "证据", "出处", "锚点", "引文", "定位"],
    "answers": ["answer", "qa", "question", "问答", "回答", "答案", "问题"],
    "summary": ["summary", "abstract_note", "摘要", "总结", "梗概", "overview"],
    "limitations": ["limitation", "局限", "不足", "限制"],
    "translation": ["translation", "translate", "翻译", "译文"],
    "tables": ["table", "表格", "数据表", "figure", "图表"],
}


def now():
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def jload(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def jdump(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def sh(args, quiet=False):
    p = subprocess.run([sys.executable] + args, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if not quiet and p.stdout.strip():
        print(p.stdout.strip())
    if p.returncode not in (0, 1) and p.stderr.strip():
        print(p.stderr.strip()[-1500:], file=sys.stderr)
    return p


# ------------------------------------------------------------------ case reading

def find_pdfs(case, root):
    """PDFs named in the case, then any PDF next to it, then a shallow walk."""
    seen, out = set(), []

    def add(p):
        p = os.path.abspath(p)
        if p not in seen and p.lower().endswith(".pdf") and os.path.exists(p):
            seen.add(p)
            out.append(p)

    def walk(node):
        if isinstance(node, dict):
            for k, v in node.items():
                if isinstance(v, str) and v.lower().endswith(".pdf"):
                    add(os.path.join(root, v))
                    add(v)
                else:
                    walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(case)
    for name in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        if name.lower().endswith(".pdf"):
            add(os.path.join(root, name))
    if not out:
        for dirpath, _, files in os.walk(root):
            if dirpath.count(os.sep) - root.count(os.sep) > 2:
                continue
            for f in files:
                if f.lower().endswith(".pdf"):
                    add(os.path.join(dirpath, f))
    return out


def contract_of(case):
    for key in ("output_contract", "outputContract", "outputs", "expected_outputs",
                "required_outputs", "回答要求", "输出要求"):
        v = case.get(key)
        if v:
            return v
    return {}


def contract_fields(contract):
    """Normalise many contract shapes into [(name, description)]."""
    fields = []
    if isinstance(contract, dict):
        for k, v in contract.items():
            if isinstance(v, (dict, list)):
                desc = json.dumps(v, ensure_ascii=False)[:300]
            else:
                desc = str(v)
            fields.append((k, desc))
    elif isinstance(contract, list):
        for item in contract:
            if isinstance(item, str):
                fields.append((item, ""))
            elif isinstance(item, dict):
                name = item.get("name") or item.get("field") or item.get("key") or ""
                if name:
                    fields.append((name, json.dumps(item, ensure_ascii=False)[:300]))
    return fields


def match_block(name_raw, notes):
    key = re.sub(r"[\s_\-]+", "_", str(name_raw).strip().lower())
    flat = key.replace("_", "")
    hits = []
    for block, words in SYNONYMS.items():
        for w in words:
            wl = w.lower()
            if wl in key or wl.replace("_", "") in flat:
                hits.append((len(wl), block))
    if hits:
        return sorted(hits, reverse=True)[0][1], True
    # fall back to a loose match on the note block names themselves
    for block in notes:
        if block.lower() in flat:
            return block, False
    return None, False


# ------------------------------------------------------------------------ prep

def cmd_prep(args):
    case_path = args.case
    if not os.path.exists(case_path):
        print(json.dumps({"status": "failed", "code": "missing_case", "detail": case_path},
                         ensure_ascii=False))
        return 2
    case = jload(case_path)
    root = os.path.dirname(os.path.abspath(case_path))
    work = os.path.abspath(args.work)
    os.makedirs(work, exist_ok=True)

    case_id = (case.get("case_id") or case.get("caseId") or case.get("id")
               or os.path.splitext(os.path.basename(case_path))[0])
    task_path = args.task if args.task and os.path.exists(args.task) else os.path.join(root, "task.md")
    task_text = open(task_path, encoding="utf-8", errors="replace").read() if os.path.exists(task_path) else ""

    pdfs = find_pdfs(case, root)
    report = {"case_id": case_id, "pdfs": pdfs, "task_md": task_path if task_text else None,
              "contract_fields": [f[0] for f in contract_fields(contract_of(case))]}
    if not pdfs:
        jdump(os.path.join(work, "case.json"), {"case_id": case_id, "status": "no_material"})
        print(json.dumps(report | {"status": "failed", "code": "no_pdf"}, ensure_ascii=False))
        return 2

    docs = []
    for i, pdf in enumerate(pdfs[:4]):
        out = os.path.join(work, "docmodel%s.json" % ("" if i == 0 else "_%d" % i))
        p = sh([os.path.join(HERE, "pdf_extract.py"), "--pdf", pdf, "--out", out], quiet=True)
        try:
            summary = json.loads(p.stdout.strip().splitlines()[-1])
        except Exception:  # noqa: BLE001
            summary = {"status": "failed", "detail": p.stderr[-400:]}
        docs.append({"pdf": pdf, "docmodel": out, "extract": summary})
        if summary.get("status") in ("ok", "degraded"):
            sh([os.path.join(HERE, "build_evidence.py"), "--doc", out,
                "--out", os.path.join(work, "evidence%s.md" % ("" if i == 0 else "_%d" % i)),
                "--task", task_path if task_text else ""], quiet=True)

    brief = ["# Case brief", "", "case_id: `%s`" % case_id, ""]
    if task_text:
        brief += ["## Task (verbatim, first 2500 chars)", "", task_text.strip()[:2500], ""]
    brief += ["## Material", ""]
    for d in docs:
        e = d["extract"]
        brief.append("- `%s` -> %s pages, %s sections, %s spans, status=%s%s" % (
            os.path.basename(d["pdf"]), e.get("pages"), e.get("sections"), e.get("spans"),
            e.get("status"), (" issues=" + ",".join(e.get("issues") or [])) if e.get("issues") else ""))
    fields = contract_fields(contract_of(case))
    brief += ["", "## Output contract", ""]
    if fields:
        for name, desc in fields:
            brief.append("- `%s` - %s" % (name, desc[:160]))
    else:
        brief.append("- (no output_contract found; result.json will carry the full note bundle)")
    brief += ["", "## Next", "",
              "1. Read `evidence.md` (span ids are the only legal citation unit).",
              "2. Write `%s` following references/note-schema.md." % os.path.join(work, "notes.json"),
              "3. Run: python scripts/run_case.py finalize --case %s --work %s" % (case_path, work)]
    open(os.path.join(work, "brief.md"), "w", encoding="utf-8").write("\n".join(brief) + "\n")
    jdump(os.path.join(work, "case.json"), {"case_id": case_id, "case": case,
                                            "pdfs": pdfs, "contract": contract_of(case),
                                            "task_md": task_text[:20000], "at": now()})

    ok = any(d["extract"].get("status") in ("ok", "degraded") for d in docs)
    print(json.dumps(report | {"status": "ok" if ok else "failed", "docs": docs,
                               "brief": os.path.join(work, "brief.md")}, ensure_ascii=False))
    return 0 if ok else 1


# -------------------------------------------------------------------- finalize

def evidence_index(notes, doc):
    idx = {s["id"]: s for s in doc.get("spans", [])}
    used = {}
    def walk(node):
        if isinstance(node, dict):
            for sid in node.get("span_ids") or []:
                if sid in idx and sid not in used:
                    sp = idx[sid]
                    used[sid] = {"span_id": sid, "page": sp["page"], "section_id": sp["section"],
                                 "quote": sp["text"], "sha1": sp["sha1"]}
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
    walk(notes)
    return [used[k] for k in sorted(used)]


def render_md(notes, doc):
    card = notes.get("paper_card") or {}
    L = ["# %s" % (card.get("title", {}).get("value") if isinstance(card.get("title"), dict)
                   else card.get("title") or doc["meta"].get("title_guess")), ""]
    L.append("`case_id: %s` · pages %s · %s" % (notes.get("case_id"), doc["source"]["pages"],
                                                doc["meta"].get("language")))
    L += ["", "## 论文卡片", "", "| 字段 | 内容 | 状态 | 锚点 |", "|---|---|---|---|"]
    for k in ("research_question", "data", "method", "limitations"):
        v = card.get(k) or {}
        if isinstance(v, dict):
            L.append("| %s | %s | %s | %s |" % (k, str(v.get("value", ""))[:200],
                                                v.get("status", ""), ", ".join(v.get("span_ids") or []) or "-"))
    for f in card.get("main_findings") or []:
        L.append("| main_finding | %s | %s | %s |" % (str(f.get("text", ""))[:200],
                                                      f.get("status", ""), ", ".join(f.get("span_ids") or []) or "-"))
    L += ["", "## 章节笔记", ""]
    for sn in notes.get("section_notes") or []:
        L.append("### [%s] %s  (p%s)" % (sn.get("section_id"), sn.get("title"),
                                         "-".join(map(str, sn.get("page_range") or []))))
        purpose = sn.get("purpose")
        if isinstance(purpose, dict) and purpose.get("text"):
            L.append("- 目的：%s `%s`" % (purpose["text"], ", ".join(purpose.get("span_ids") or [])))
        for kp in sn.get("key_points") or []:
            L.append("- %s `%s`" % (kp.get("text", ""), ", ".join(kp.get("span_ids") or [])))
        if sn.get("carries"):
            L.append("- 承接：%s" % sn["carries"])
        L.append("")
    if notes.get("knowledge_points"):
        L += ["## 知识点", ""]
        for kp in notes["knowledge_points"]:
            L.append("- **%s**（%s）：%s `%s`" % (kp.get("term"), kp.get("type"),
                                                 kp.get("definition"), ", ".join(kp.get("span_ids") or [])))
        L.append("")
    if notes.get("answers"):
        L += ["## 问答", ""]
        for a in notes["answers"]:
            L.append("**%s** %s" % (a.get("question_id"), a.get("question")))
            L.append("")
            L.append("> %s  `%s`" % (a.get("answer"), ", ".join(a.get("span_ids") or [])))
            L.append("")
    u = notes.get("uncertainty") or {}
    if any(u.get(k) for k in ("not_reported", "ambiguous", "conflicts")):
        L += ["## 未报告 / 冲突", ""]
        for k in ("not_reported", "ambiguous"):
            for x in u.get(k) or []:
                L.append("- %s：%s" % (k, x if isinstance(x, str) else json.dumps(x, ensure_ascii=False)))
        for c in u.get("conflicts") or []:
            L.append("- 冲突：%s - %s（%s）" % (c.get("field"), c.get("detail"),
                                              ", ".join(c.get("span_ids") or [])))
    return "\n".join(L) + "\n"


def cmd_finalize(args):
    work = os.path.abspath(args.work)
    meta_path = os.path.join(work, "case.json")
    if os.path.exists(meta_path):
        meta = jload(meta_path)
    elif getattr(args, "case", None) and os.path.exists(args.case):
        meta = jload(args.case)
    else:
        meta = {}
    case_id = meta.get("case_id") or args.case_id or "unknown"
    notes_path = args.notes or os.path.join(work, "notes.json")
    if not os.path.exists(notes_path):
        print(json.dumps({"status": "failed", "code": "missing_notes", "detail": notes_path},
                         ensure_ascii=False))
        return 2
    doc_path = os.path.join(work, "docmodel.json")
    if not os.path.exists(doc_path):
        print(json.dumps({"status": "failed", "code": "missing_docmodel"}, ensure_ascii=False))
        return 2
    notes = jload(notes_path)
    doc = jload(doc_path)
    notes.setdefault("case_id", case_id)
    notes["case_id"] = case_id

    v = sh([os.path.join(HERE, "verify_notes.py"), "--doc", doc_path, "--notes", notes_path,
            "--out", os.path.join(work, "verify.json")], quiet=True)
    try:
        verify = json.loads(v.stdout.strip().splitlines()[-1])
    except Exception:  # noqa: BLE001
        verify = {"status": "unknown", "detail": v.stderr[-500:]}

    notes["evidence_index"] = evidence_index(notes, doc)
    notes["run"] = notes.get("run") or {}
    notes["run"].update({"tool": "docanchor/1.0", "finished_at": now(),
                         "verification": verify})

    out_dir = os.path.abspath(args.out_dir)
    os.makedirs(out_dir, exist_ok=True)
    jdump(os.path.join(out_dir, "notes.json"), notes)
    open(os.path.join(out_dir, "notes.md"), "w", encoding="utf-8").write(render_md(notes, doc))

    contract = meta.get("contract") or contract_of(meta) or {}
    fields = contract_fields(contract)
    result, unmapped = {"case_id": case_id}, []
    for name, desc in fields:
        block, exact = match_block(name, notes)
        if block and block in notes and notes[block]:
            result[name] = notes[block]
        elif block == "summary":
            result[name] = notes.get("summary") or render_md(notes, doc)
        else:
            unmapped.append({"field": name, "contract": desc[:200]})
            result[name] = notes if not fields else render_md(notes, doc)
    result.update({
        "case_id": case_id,
        "status": "partial" if verify.get("status") in ("partial", "fail") else "success",
        "sources": {"pdf": doc["source"], "doc_id": doc["doc_id"]},
        "evidence": notes["evidence_index"],
        "uncertainty": notes.get("uncertainty") or {},
        "verification": verify,
        "notes_md": os.path.join(out_dir, "notes.md"),
        "unmapped_contract_fields": unmapped,
    })
    jdump(os.path.join(out_dir, "result.json"), result)
    print(json.dumps({"status": result["status"], "case_id": case_id,
                      "contract_fields": [f[0] for f in fields],
                      "unmapped": [u["field"] for u in unmapped],
                      "verify": verify.get("status"),
                      "out": os.path.join(out_dir, "result.json")}, ensure_ascii=False))
    return 0 if result["status"] == "success" else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description="docanchor case runner")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p1 = sub.add_parser("prep", help="case.json -> docmodel + evidence pack + brief")
    p1.add_argument("--case", default="/input/case.json")
    p1.add_argument("--task", default="/input/task.md")
    p1.add_argument("--work", default="/app/work")
    p2 = sub.add_parser("finalize", help="notes.json -> verified result.json")
    p2.add_argument("--case", default="/input/case.json")
    p2.add_argument("--work", default="/app/work")
    p2.add_argument("--notes", default=None)
    p2.add_argument("--out-dir", default="/app/output")
    p2.add_argument("--case-id", default=None)
    args = ap.parse_args(argv)
    return cmd_prep(args) if args.cmd == "prep" else cmd_finalize(args)


if __name__ == "__main__":
    sys.exit(main())
