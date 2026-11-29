#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""verify_notes.py - the gate between "the model wrote notes" and "the notes are usable".

Checks, in order of severity
----------------------------
HARD (exit 1, must be fixed before delivery)
  anchor_unresolved   a cited span id does not exist in the docmodel
  quote_mismatch      the quote is not a verbatim substring of the cited span
  case_id_missing     result would not be attributable to a case
  section_missing     a top-level body section of the paper has no note at all

SOFT (reported, delivery allowed with status=partial)
  number_unsupported  a number in a claim appears in none of its cited spans
  anchor_on_uncertain a claim rests only on a page whose column order is uncertain
  alias_collision     two knowledge points share a term with different definitions
  field_incomplete    a paper-card field is neither filled nor declared not_reported
  derived_unmarked    a number appears derived (sum/ratio) but is not marked as such

Machine-decidable vs human-decidable is stated per check in references/quality-gates.md.
Exit codes: 0 pass (soft warnings allowed), 1 hard failure, 3 bad input.
"""
import argparse
import json
import os
import re
import sys

NUM = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)?%?")
FIELD_STATUS = {"reported", "derived", "not_reported", "ambiguous", "conflicting"}
CARD_FIELDS = ["title", "research_question", "data", "method", "main_findings", "limitations"]
SECTION_FIELDS = ["purpose", "key_points"]


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def span_index(doc):
    return {s["id"]: s for s in doc.get("spans", [])}


def collect_claims(notes):
    """Yield (where, text, span_ids, obj) for every anchored statement."""
    out = []
    card = notes.get("paper_card") or {}
    for k, v in card.items():
        if isinstance(v, dict) and "text" in v:
            out.append(("paper_card.%s" % k, v.get("text", ""), v.get("span_ids") or [], v))
        elif isinstance(v, list):
            for i, item in enumerate(v):
                if isinstance(item, dict) and "text" in item:
                    out.append(("paper_card.%s[%d]" % (k, i), item.get("text", ""),
                                item.get("span_ids") or [], item))
    for sn in notes.get("section_notes") or []:
        for i, kp in enumerate(sn.get("key_points") or []):
            if isinstance(kp, dict):
                out.append(("section_notes[%s].key_points[%d]" % (sn.get("section_id"), i),
                            kp.get("text", ""), kp.get("span_ids") or [], kp))
        for f in SECTION_FIELDS:
            v = sn.get(f)
            if isinstance(v, dict) and "text" in v:
                out.append(("section_notes[%s].%s" % (sn.get("section_id"), f),
                            v.get("text", ""), v.get("span_ids") or [], v))
    for i, kp in enumerate(notes.get("knowledge_points") or []):
        if isinstance(kp, dict):
            out.append(("knowledge_points[%d]" % i, kp.get("definition", ""),
                        kp.get("span_ids") or [], kp))
    for i, a in enumerate(notes.get("answers") or []):
        if isinstance(a, dict):
            out.append(("answers[%d]" % i, a.get("answer", ""), a.get("span_ids") or [], a))
    return out


def numbers_in(text):
    return [m.group(0) for m in NUM.finditer(text or "")]


def norm_digits(s):
    """'41 . 0' and '41.0' must compare equal: PDF extraction splits numerals."""
    s = re.sub(r"\s+", " ", s or "")
    s = re.sub(r"(?<=\d)\s+(?=[\d.])", "", s)
    return re.sub(r"(?<=\d\.)\s+(?=\d)", "", s)


REF_PAT = re.compile(r"(§\s*\d+(?:\.\d+)*|\b(?:Section|Sec\.|Fig\.|Figure|Table|Eq\.|Equation)\s*\d+"
                     r"|第\s*\d+\s*[章节表图])", re.I)


def numbers_in(text):
    """Numbers that carry data; cross-references (Section 3.1, Table 2) are not data."""
    return [m.group(0) for m in NUM.finditer(REF_PAT.sub(" ", text or ""))]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--doc", required=True)
    ap.add_argument("--notes", required=True)
    ap.add_argument("--out", default=None, help="verification report json")
    ap.add_argument("--strict", action="store_true", help="treat soft issues as failures")
    args = ap.parse_args(argv)

    try:
        doc = load(args.doc)
        notes = load(args.notes)
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"status": "bad_input", "detail": str(e)[:300]}, ensure_ascii=False))
        return 3

    idx = span_index(doc)
    issues = {"hard": [], "soft": [], "warnings": []}
    stats = {"claims": 0, "anchored": 0, "quotes_ok": 0, "quote_checked": 0,
             "numbers": 0, "numbers_supported": 0,
             "sections_expected": 0, "sections_noted": 0}

    if not notes.get("case_id"):
        issues["hard"].append({"code": "case_id_missing", "detail": "notes.case_id is empty"})

    # ---- section coverage: the paper's own top-level body sections must be present
    body_chars = sum(s.get("char_count") or 0 for s in doc["sections"]
                     if s.get("role") in ("abstract", "body")) or 1
    min_chars = max(400, int(0.03 * body_chars))
    expected = [s for s in doc["sections"]
                if s.get("role") in ("abstract", "body")
                and ((s.get("level") or 1) <= 2 and (s.get("char_count") or 0) >= min_chars
                     or s.get("role") == "abstract")]
    noted = {sn.get("section_id") for sn in notes.get("section_notes") or []}
    stats["sections_expected"] = len(expected)
    stats["sections_noted"] = sum(1 for s in expected if s["id"] in noted)
    for s in expected:
        if s["id"] not in noted:
            issues["hard"].append({"code": "section_missing", "section_id": s["id"],
                                   "detail": "no note for '%s' (p%s)" % (s["title"][:60],
                                                                         s.get("page_start"))})

    # ---- anchors + quotes + numbers
    for where, text, sids, obj in collect_claims(notes):
        if not (text or sids):
            continue
        stats["claims"] += 1
        resolved = []
        for sid in sids:
            sp = idx.get(sid)
            if not sp:
                issues["hard"].append({"code": "anchor_unresolved", "where": where, "span_id": sid,
                                       "detail": "span id not in docmodel"})
                continue
            resolved.append(sp)
        if resolved:
            stats["anchored"] += 1
        quote = (obj.get("quote") or "").strip()
        if quote and resolved:
            stats["quote_checked"] += 1
            norm = lambda s: re.sub(r"\s+", " ", s).strip()
            if any(norm(quote) in norm(sp["text"]) for sp in resolved):
                stats["quotes_ok"] += 1
            else:
                issues["hard"].append({"code": "quote_mismatch", "where": where,
                                       "detail": "quote is not verbatim inside any cited span",
                                       "quote": quote[:160]})
        # numbers must be traceable to the cited evidence, or be marked derived
        nums = numbers_in(text)
        if nums:
            hay = norm_digits(" ".join(sp["text"] for sp in resolved) + " " + " ".join(
                sp["text"] for sp in idx.values()
                if resolved and sp["section"] == resolved[0]["section"]))
            unsupported = [n for n in nums if norm_digits(n) not in hay]
            stats["numbers"] += len(nums)
            stats["numbers_supported"] += len(nums) - len(unsupported)
            if unsupported:
                code = "derived_unmarked" if obj.get("derived") else "number_unsupported"
                issues["soft"].append({"code": code, "where": where,
                                       "numbers": unsupported[:6],
                                       "detail": "not found in cited spans or their section"})
        if resolved and all(sp.get("order_uncertain") for sp in resolved):
            issues["warnings"].append({"code": "anchor_on_uncertain", "where": where,
                                       "pages": sorted({sp["page"] for sp in resolved}),
                                       "detail": "page has uncertain column order; add a second anchor"})

    # ---- field completeness on the paper card
    card = notes.get("paper_card") or {}
    for f in CARD_FIELDS:
        v = card.get(f)
        if v is None:
            issues["soft"].append({"code": "field_incomplete", "field": f,
                                   "detail": "missing; declare it explicitly, even as not_reported"})
            continue
        vals = v if isinstance(v, list) else [v]
        for item in vals:
            if isinstance(item, dict):
                st = item.get("status", "reported")
                if st not in FIELD_STATUS:
                    issues["soft"].append({"code": "field_incomplete", "field": f,
                                           "detail": "status '%s' not in %s" % (st, sorted(FIELD_STATUS))})
                if st == "not_reported" and item.get("span_ids"):
                    issues["soft"].append({"code": "field_contradiction", "field": f,
                                           "detail": "declared not_reported but carries anchors"})

    # ---- knowledge point hygiene
    by_term = {}
    for kp in notes.get("knowledge_points") or []:
        term = re.sub(r"\s+", " ", (kp.get("term") or "").strip().lower())
        if not term:
            continue
        by_term.setdefault(term, []).append(kp)
    for term, kps in by_term.items():
        if len(kps) > 1:
            defs = {re.sub(r"\s+", " ", (k.get("definition") or "").strip().lower()) for k in kps}
            if len(defs) > 1:
                issues["soft"].append({"code": "alias_collision", "term": term,
                                       "detail": "%d knowledge points share this term with different "
                                                 "definitions; merge or mark the contrast" % len(kps)})

    hard_codes = {i["code"] for i in issues["hard"]}
    status = "fail" if issues["hard"] else ("partial" if issues["soft"] else "pass")
    if args.strict and issues["soft"]:
        status = "fail"
    report = {
        "status": status,
        "hard_codes": sorted(hard_codes),
        "stats": stats | {
            "anchor_rate": round(stats["anchored"] / stats["claims"], 3) if stats["claims"] else 0.0,
            "quote_exact_rate": round(stats["quotes_ok"] / stats["quote_checked"], 3)
                                if stats["quote_checked"] else None,
            "number_support_rate": round(stats["numbers_supported"] / stats["numbers"], 3)
                                   if stats["numbers"] else None,
            "section_coverage": round(stats["sections_noted"] / stats["sections_expected"], 3)
                                if stats["sections_expected"] else 1.0,
        },
        "issues": issues,
    }
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=1)
    print(json.dumps({"status": status, **report["stats"],
                      "hard": [i["code"] for i in issues["hard"]][:6],
                      "soft": [i["code"] for i in issues["soft"]][:6]}, ensure_ascii=False))
    return 0 if status != "fail" else 1


if __name__ == "__main__":
    sys.exit(main())
