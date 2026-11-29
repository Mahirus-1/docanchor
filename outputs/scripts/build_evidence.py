#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_evidence.py - turn docmodel.json into a compact, citable evidence pack.

The pack is what the reading agent actually reads. It is grouped by the paper's own
sections, and every sentence carries the span id that verify_notes.py will re-resolve.
Writing notes then becomes selecting ids, not retyping prose - which is what keeps
quotes exact and anchors honest under a limited context budget.

Usage
  python build_evidence.py --doc work/docmodel.json --out work/evidence.md
  python build_evidence.py --doc work/docmodel.json --out work/evidence.md --section sec:07
  python build_evidence.py --doc work/docmodel.json --out work/evidence.md --max-chars 60000
"""
import argparse
import json
import os
import re
import sys

CUE = [
    ("question", r"\b(we (ask|address|study|investigate|examine)|this (paper|work|study) (asks|addresses|studies)|research question|aim(ed)? to)\b"),
    ("finding", r"\b(we (find|show|observe|demonstrate|report)|results? (show|indicate|suggest|reveal)|our results|we achieve|outperform)\b"),
    ("method", r"\b(we (train|use|apply|propose|introduce|build|compute|measure)|dataset|corpus|architecture|algorithm|procedure|protocol)\b"),
    ("limit", r"\b(however|limitation|limited|caveat|future work|does not|fail(s|ed)? to|remains? (unclear|open)|cannot)\b"),
    ("assume", r"\b(assum(e|es|ing|ption)|condition(s|ed)? on|provided that|under the|in the case|only if|hold(s)? when)\b"),
    ("number", r"\b\d+(\.\d+)?\s*(%|percent|x|times|B|M|K|GB|hours?|days?|epochs?|layers?)\b"),
]

def score_span(sp, idx, sec_len):
    s = sp["text"]
    sc = 0.0
    if idx < 2:
        sc += 3.0                                  # topic sentences carry the section's claim
    sc += min(len(sp.get("numbers") or []), 4) * 1.2
    for _, pat in CUE:
        if re.search(pat, s, re.I):
            sc += 1.4
    if 45 <= len(s) <= 320:
        sc += 0.8
    if len(s) > 500:
        sc -= 1.0
    if re.search(r"^(figure|table|fig\.)\s*\d+", s, re.I):
        sc += 0.6
    return sc


def est_tokens(text):
    # mixed zh/en: ~1 token per 3.2 chars is close enough for budgeting
    return int(len(text) / 3.2)


def section_block(sec, spans, limit, chars_left):
    head = "## [%s] %s  (p%s-%s, %s chars, role=%s%s)\n" % (
        sec["id"], sec["title"], sec["page_start"], sec["page_end"],
        sec.get("char_count", "?"), sec.get("role", "body"),
        ", level %d" % sec["level"] if sec.get("level") else "")
    lines, used = [head], len(head)
    if not spans:
        lines.append("_(no extractable sentences; heading only or figure page)_\n")
        return "".join(lines), 0
    scored = sorted(((score_span(sp, i, len(spans)), i, sp) for i, sp in enumerate(spans)),
                    key=lambda t: (-t[0], t[1]))
    keep = sorted(scored[:limit], key=lambda t: t[1])
    omitted = len(spans) - len(keep)
    for _, _, sp in keep:
        tag = ""
        if sp.get("numbers"):
            tag = " num=%s" % ",".join(sp["numbers"][:4])
        if sp.get("order_uncertain"):
            tag += " !order"
        line = '- %s p%s%s "%s"\n' % (sp["id"], sp["page"], tag,
                                      sp["text"].replace("\n", " ").strip())
        if used + len(line) > chars_left:
            break
        lines.append(line)
        used += len(line)
    if omitted > 0:
        lines.append("_(%d more sentences in this section; ask for --section %s)_\n" % (omitted, sec["id"]))
    return "".join(lines), used


def build(doc, task_text, only_section=None, max_chars=70000, per_section=14):
    spans_by_sec = {}
    for sp in doc["spans"]:
        spans_by_sec.setdefault(sp["section"], []).append(sp)
    q = doc.get("quality", {})
    out = []
    out.append("# Evidence pack - %s\n" % (doc["meta"].get("title_guess") or "(untitled)"))
    out.append("doc_id: %s | pages: %d | language: %s | backend: %s%s | status: %s\n" % (
        doc["doc_id"], doc["source"]["pages"], q.get("language", "?"),
        doc["source"].get("backend", "?"),
        "" if doc["source"].get("real_boxes", True) else " (word boxes approximated)",
        q.get("status", "?")))
    if q.get("issues"):
        out.append("\nquality issues: " + "; ".join(
            "%s%s" % (i["code"], (" p" + ",".join(map(str, i["pages"][:6]))) if i.get("pages") else "")
            for i in q["issues"]) + "\n")
    out.append("\nSpan id = the only legal citation unit. Quote only text that appears "
               "inside a listed span. `!order` marks a page whose column order is uncertain: "
               "usable, but not as the only support for a key claim.\n\n")
    if task_text:
        out.append("## TASK (verbatim)\n" + task_text.strip()[:4000] + "\n\n")

    out.append("## SECTIONS\n\n")
    used = sum(len(x) for x in out)
    for sec in doc["sections"]:
        if only_section and sec["id"] != only_section:
            continue
        if sec.get("role") in ("references",) and not only_section:
            out.append("## [%s] %s  (p%s-%s, role=references - excluded from notes by default)\n\n"
                       % (sec["id"], sec["title"], sec["page_start"], sec["page_end"]))
            continue
        block, n = section_block(sec, spans_by_sec.get(sec["id"], []), per_section,
                                 max(4000, max_chars - used))
        out.append(block + "\n")
        used += n
        if used > max_chars:
            out.append("_(budget reached; remaining sections omitted. Re-run with --section ID "
                       "or a larger --max-chars.)_\n")
            break
    return "".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--doc", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--task", default=None, help="task.md to quote at the top of the pack")
    ap.add_argument("--section", default=None, help="emit one section only")
    ap.add_argument("--max-chars", type=int, default=70000)
    ap.add_argument("--per-section", type=int, default=14)
    args = ap.parse_args(argv)

    doc = json.load(open(args.doc, encoding="utf-8"))
    if doc.get("status") == "unreadable":
        print(json.dumps({"status": "unreadable", "code": doc.get("code")}, ensure_ascii=False))
        return 2
    task = ""
    if args.task and os.path.exists(args.task):
        task = open(args.task, encoding="utf-8", errors="replace").read()
    text = build(doc, task, args.section, args.max_chars, args.per_section)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(text)
    print(json.dumps({"out": os.path.abspath(args.out), "chars": len(text),
                      "est_tokens": est_tokens(text), "sections": len(doc["sections"])},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
