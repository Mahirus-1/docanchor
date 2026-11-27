#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pdf_extract.py - turn a PDF into a page/block/section/span anchored docmodel.

Why this exists
---------------
Every later note in this skill cites a *span id*. A span is the smallest text unit
we are willing to quote (one sentence, in one block, on one page). Because the span
id is generated here - from the real page geometry - the writer stage cannot invent
a citation: it can only point at something that exists. verify_notes.py re-reads
this file and re-derives page + bbox + text for each cited id.

Backends (first that works wins):
  1. PyMuPDF (fitz)      - best word boxes, bold flag
  2. pdfplumber          - word boxes via chars
  3. pdftotext -bbox     - poppler XML, word boxes
  4. pypdf               - text-matrix positions, no true boxes (degraded)

Usage
  python pdf_extract.py --pdf paper.pdf --out work/docmodel.json
  python pdf_extract.py --pdf paper.pdf --out work/docmodel.json --max-pages 80
Exit codes: 0 ok / degraded, 2 unreadable (encrypted, corrupt, no pages), 3 bad args.
"""
import argparse
import hashlib
import json
import os
import re
import statistics
import subprocess
import sys
import tempfile
import unicodedata

# ----------------------------------------------------------------------------- io

def sha256_file(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(chunk), b""):
            h.update(b)
    return h.hexdigest()


def sha1_8(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]


# ------------------------------------------------------------------------ backends

class DocError(Exception):
    def __init__(self, code, detail):
        super().__init__(detail)
        self.code = code
        self.detail = detail


class Page:
    def __init__(self, number, width, height):
        self.number = number          # 1-based, as a reader counts pages
        self.width = width
        self.height = height
        self.items = []               # list of dicts, see _item()
        self.has_images = 0


def _item(x0, y0, x1, y1, size, bold, text, rot=0.0):
    return {"x0": float(x0), "y0": float(y0), "x1": float(x1), "y1": float(y1),
            "size": float(size or 0.0), "bold": bool(bold), "text": text,
            "rot": float(rot)}


def _backend_fitz(path):
    import fitz  # PyMuPDF
    doc = fitz.open(path)
    if doc.needs_pass:
        raise DocError("encrypted", "PDF needs a password (PyMuPDF)")
    pages = []
    for i, page in enumerate(doc):
        pg = Page(i + 1, page.rect.width, page.rect.height)
        d = page.get_text("dict")
        for b in d.get("blocks", []):
            if b.get("type") != 0:
                if b.get("type") == 1:
                    pg.has_images += 1
                continue
            for line in b.get("lines", []):
                for sp in line.get("spans", []):
                    t = sp.get("text", "")
                    if not t.strip():
                        continue
                    x0, y0, x1, y1 = sp["bbox"]
                    bold = bool(sp.get("flags", 0) & 16) or "bold" in str(sp.get("font", "")).lower()
                    pg.items.append(_item(x0, y0, x1, y1, sp.get("size", 0), bold, t))
        pg.has_images += len(page.get_images(full=False))
        pages.append(pg)
    meta = doc.metadata or {}
    return pages, {"title": meta.get("title") or "", "backend": "fitz", "real_boxes": True}


def _backend_pdfplumber(path):
    import pdfplumber
    pages = []
    with pdfplumber.open(path) as pdf:
        if getattr(pdf, "is_encrypted", False) and not pdf.pages:
            raise DocError("encrypted", "PDF needs a password (pdfplumber)")
        for i, page in enumerate(pdf.pages):
            pg = Page(i + 1, float(page.width), float(page.height))
            pg.has_images = len(page.images or [])
            for w in page.extract_words(extra_attrs=["size", "fontname"], keep_blank_chars=False):
                bold = "bold" in str(w.get("fontname", "")).lower()
                pg.items.append(_item(w["x0"], w["top"], w["x1"], w["bottom"],
                                      w.get("size", 0), bold, w["text"]))
            pages.append(pg)
    return pages, {"title": "", "backend": "pdfplumber", "real_boxes": True}


def _backend_poppler_bbox(path):
    """pdftotext -bbox gives word boxes and page sizes as XML. No font size: inferred."""
    exe = os.environ.get("PDFTOTEXT_BIN") or "pdftotext"
    try:
        out = subprocess.run([exe, "-bbox", "-enc", "UTF-8", path, "-"],
                             capture_output=True, timeout=300)
    except FileNotFoundError:
        raise DocError("backend_missing", "pdftotext not installed")
    if out.returncode != 0:
        err = out.stderr.decode("utf-8", "replace")[:400]
        if "password" in err.lower() or "encrypted" in err.lower():
            raise DocError("encrypted", err)
        raise DocError("backend_failed", err or "pdftotext failed")
    xml = out.stdout.decode("utf-8", "replace")
    pages = []
    for pi, pm in enumerate(re.finditer(r"<page\b([^>]*)>(.*?)</page>", xml, re.S), start=1):
        attrs = dict(re.findall(r'(\w+)="([^"]*)"', pm.group(1)))
        w, h = float(attrs.get("width", 612)), float(attrs.get("height", 792))
        pg = Page(pi, w, h)
        for lm in re.finditer(r"<line\b[^>]*>(.*?)</line>", pm.group(2), re.S):
            words = re.findall(
                r'<word\b[^>]*xMin="([\d.]+)"[^>]*yMin="([\d.]+)"[^>]*xMax="([\d.]+)"[^>]*yMax="([\d.]+)"[^>]*>(.*?)</word>',
                lm.group(1), re.S)
            for x0, y0, x1, y1, txt in words:
                txt = _unescape(txt)
                if not txt.strip():
                    continue
                pg.items.append(_item(x0, y0, x1, y1, 0.0, False, txt))
        pages.append(pg)
    return pages, {"title": "", "backend": "pdftotext-bbox", "real_boxes": True}


def _unescape(s):
    return (s.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"')
             .replace("&apos;", "'").replace("&amp;", "&"))


def _backend_pypdf(path):
    from pypdf import PdfReader
    try:
        r = PdfReader(path)
    except Exception as e:  # noqa: BLE001 - pypdf raises many types on corrupt files
        raise DocError("corrupt", str(e)[:300])
    if r.is_encrypted:
        try:
            ok = r.decrypt("")
        except Exception:  # noqa: BLE001
            ok = 0
        if not ok:
            raise DocError("encrypted", "PDF needs a password (pypdf)")
    pages = []
    for i, page in enumerate(r.pages):
        box = page.mediabox
        pg = Page(i + 1, float(box.width), float(box.height))
        try:
            pg.has_images = len(page.images)
        except Exception:  # noqa: BLE001
            pg.has_images = 0

        def visitor(text, cm, tm, fd, fs, _pg=pg):
            t = text.replace("\r", "").replace("\n", " ")
            if not t.strip():
                return
            x, y = _eff_pos(cm, tm)
            bold = False
            try:
                base = str(fd.get("/BaseFont", "")) if hasattr(fd, "get") else ""
                bold = "bold" in base.lower() or "black" in base.lower()
            except Exception:  # noqa: BLE001
                bold = False
            size = float(fs or 0) * abs(float(tm[0]) or 1.0)
            try:
                rot = 0.0 if abs(float(cm[1])) < 0.01 and abs(float(cm[2])) < 0.01 else 90.0
                if abs(float(tm[1])) > 0.01 or abs(float(tm[2])) > 0.01:
                    rot = 90.0
            except Exception:  # noqa: BLE001
                rot = 0.0
            _pg.items.append(_item(x, y, x + max(len(t) * size * 0.45, 1.0), y, size, bold, t, rot))

        try:
            page.extract_text(visitor_text=visitor)
        except Exception:  # noqa: BLE001
            pass
        pages.append(pg)
    meta = r.metadata or {}
    return pages, {"title": str(meta.get("/Title", "") or ""), "backend": "pypdf",
                   "real_boxes": False}


def _eff_pos(cm, tm):
    """Effective device position of the text start, tm composed with cm."""
    try:
        x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
        y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
        return float(x), float(y)
    except Exception:  # noqa: BLE001
        return float(tm[4]), float(tm[5])


def load_pages(path, backend=None):
    order = [backend] if backend else ["fitz", "pdfplumber", "poppler", "pypdf"]
    errors = []
    for name in order:
        fn = {"fitz": _backend_fitz, "pdfplumber": _backend_pdfplumber,
              "poppler": _backend_poppler_bbox, "pypdf": _backend_pypdf}[name]
        try:
            pages, meta = fn(path)
            if pages:
                return pages, meta, errors
            errors.append({"backend": name, "code": "no_pages", "detail": "zero pages"})
        except DocError as e:
            if e.code == "encrypted":
                raise
            errors.append({"backend": name, "code": e.code, "detail": e.detail})
        except ImportError:
            errors.append({"backend": name, "code": "not_installed", "detail": name})
        except Exception as e:  # noqa: BLE001
            errors.append({"backend": name, "code": "error", "detail": str(e)[:200]})
    raise DocError("unreadable", "no backend could open the PDF: %s" % errors)


# -------------------------------------------------------------------- layout pass

HEADING_WORDS = (
    "abstract", "introduction", "background", "related work", "method", "methods",
    "methodology", "materials and methods", "approach",
    "experiments", "experiment", "experimental setup", "results", "result",
    "discussion", "analysis", "evaluation", "conclusion", "conclusions",
    "limitations", "future work", "references", "bibliography", "acknowledgments",
    "acknowledgements", "appendix", "supplementary", "supplemental", "摘要", "引言",
    "前言", "方法", "材料与方法", "结果", "讨论", "结论", "参考文献", "致谢", "附录",
)
REF_HEAD = re.compile(r"^\s*(references|bibliography|参考文献)\s*$", re.I)
CAPTION = re.compile(r"^\s*(fig(?:ure)?\.?|table|tab\.|图|表)\s*([0-9]+|[IVX]+)\b", re.I)
NUM_HEAD = re.compile(r"^\s*((?:\d+|[IVX]+)(?:\.\d+){0,3})\.?\s+(\S.{0,90})$")


def estimate_body_size(items):
    sizes = [it["size"] for it in items if it["size"] > 0 and len(it["text"].strip()) > 1]
    if not sizes:
        return 0.0
    # mode of rounded sizes, robust to a few large titles
    buckets = {}
    for s in sizes:
        k = round(s * 2) / 2
        buckets[k] = buckets.get(k, 0) + 1
    return max(buckets.items(), key=lambda kv: kv[1])[0]


def group_lines(items, tol_ratio=0.45):
    """Cluster items into visual lines: same baseline (within a fraction of font size)."""
    items = sorted(items, key=lambda it: (-it["y0"], it["x0"]))
    lines = []
    for it in items:
        placed = False
        for ln in reversed(lines[-3:]):
            h = max(it["size"], ln["size"], 6.0)
            if abs(it["y0"] - ln["y0"]) <= tol_ratio * h:
                ln["items"].append(it)
                ln["y0"] = max(ln["y0"], it["y0"])
                ln["size"] = max(ln["size"], it["size"])
                placed = True
                break
        if not placed:
            lines.append({"y0": it["y0"], "size": it["size"], "items": [it]})
    for ln in lines:
        ln["items"].sort(key=lambda it: it["x0"])
        ln["x0"] = min(it["x0"] for it in ln["items"])
        ln["x1"] = max(it["x1"] for it in ln["items"])
        ln["y1"] = min(it["y1"] for it in ln["items"])
        ln["text"] = join_words([it["text"] for it in ln["items"]])
        ln["bold"] = sum(1 for it in ln["items"] if it["bold"]) >= max(1, len(ln["items"]) // 2)
    lines.sort(key=lambda ln: (-ln["y0"], ln["x0"]))
    return lines


def join_words(words):
    out = ""
    for w in words:
        w = w.strip()
        if not w:
            continue
        if not out:
            out = w
        elif re.search(r"[\u3400-\u9fff]$", out) or re.match(r"^[\u3400-\u9fff，。、；：（）]", w):
            out += w
        elif out.endswith("-") and not out.endswith("--"):
            out += w
        else:
            out += " " + w
    return out


def _bands(items, tol=1.6):
    """Group runs into text bands (visual lines) by baseline."""
    bands = []
    for it in sorted(items, key=lambda d: (-d["y0"], d["x0"])):
        if bands and abs(bands[-1]["y"] - it["y0"]) <= tol:
            bands[-1]["items"].append(it)
        else:
            bands.append({"y": it["y0"], "items": [it]})
    for b in bands:
        b["items"].sort(key=lambda d: d["x0"])
    return bands


def _run_end(it, real_boxes):
    if real_boxes:
        return it["x1"]
    return it["x0"] + 0.45 * (it["size"] or 10.0) * max(1, len(it["text"].strip()))


def detect_gutter(bands, width, real_boxes):
    """x of a two-column gutter, or 0.

    A gutter is a wide horizontal jump that recurs at the same x in most bands.
    One wide jump in one line is an equation or a table; the same jump in 40% of
    the bands is a layout.
    """
    cands = []
    for b in bands:
        items = b["items"]
        if len(items) < 2:
            continue
        for a, c in zip(items, items[1:]):
            gap = c["x0"] - _run_end(a, real_boxes)
            if 0.12 * width < gap < 0.55 * width:
                # cluster on where the right-hand run starts: line lengths vary,
                # column left edges do not
                cands.append((gap, c["x0"]))
    multi = sum(1 for b in bands if len(b["items"]) >= 2)
    if len(cands) < 4 or multi < 6:
        return 0
    best = None
    for _, center in cands:
        near = [c for _, c in cands if abs(c - center) <= 9]
        need = max(4, 0.35 * multi)
        if len(near) >= need and (best is None or len(near) > best[0]):
            best = (len(near), statistics.median(near))
    if not best:
        return 0
    cut = best[1] - 8.0
    left = sum(1 for b in bands for it in b["items"] if it["x0"] < cut - 5)
    right = sum(1 for b in bands for it in b["items"] if it["x0"] >= cut - 5)
    if min(left, right) < 0.12 * (left + right):
        return 0
    return cut


def lines_from_bands(bands):
    lines = []
    for b in bands:
        it0 = b["items"][0]
        lines.append({
            "y0": b["y"], "y1": min(d["y1"] for d in b["items"]),
            "x0": min(d["x0"] for d in b["items"]), "x1": max(d["x1"] for d in b["items"]),
            "size": max(d["size"] for d in b["items"]),
            "bold": sum(1 for d in b["items"] if d["bold"]) >= max(1, len(b["items"]) // 2),
            "text": join_words([d["text"] for d in b["items"]]),
            "items": b["items"], "col": it0.get("col", 0),
        })
    return lines


def layout_page(pg, real_boxes=True):
    """Reading order for one page. Returns (lines, n_columns, n_rotated)."""
    items = [it for it in pg.items if it["text"].strip()]
    rotated = [it for it in items if it.get("rot")]
    items = [it for it in items if not it.get("rot")]
    if not items:
        return [], 1, len(rotated), False
    bands = _bands(items)
    cut = detect_gutter(bands, pg.width, real_boxes)
    if not cut:
        # a rejected gutter is worth flagging only when the jump recurs at one x;
        # stray wide jumps are equations, and equations are not a layout problem
        multi = sum(1 for b in bands if len(b["items"]) >= 2)
        jumps = [c["x0"] for b in bands for a, c in zip(b["items"], b["items"][1:])
                 if c["x0"] - _run_end(a, real_boxes) > 0.14 * pg.width
                 and 0.35 * pg.width < c["x0"] < 0.70 * pg.width]
        support = max((sum(1 for x in jumps if abs(x - j) <= 9) for j in jumps), default=0)
        return lines_from_bands(bands), 1, len(rotated), bool(multi) and support >= 0.25 * multi
    # the gutter must actually be empty: single-column text with wide lines and
    # equations produces wide jumps too, and re-ordering it would shred prose
    cross = sum(1 for b in bands for a in b["items"]
                if a["x0"] < cut - 5 < cut + 5 < _run_end(a, real_boxes))
    if cross > 0.10 * len(bands):
        return lines_from_bands(bands), 1, len(rotated), True
    left = [it for it in items if it["x0"] < cut - 5]
    right = [it for it in items if it["x0"] >= cut - 5]
    for it in left:
        it["col"] = 0
    for it in right:
        it["col"] = 1
    return (lines_from_bands(_bands(left)) + lines_from_bands(_bands(right)), 2,
            len(rotated), False)


def demote_pseudo_headings(blocks, page_width):
    """A caption fragment, a table header or a permission note is not a section title."""
    captions = [b for b in blocks if b["kind"] == "caption"]
    left_margin = min((b["x0"] for b in blocks if b["kind"] != "heading"), default=0)
    for bi, b in enumerate(blocks):
        if b["kind"] != "heading":
            continue
        t = b["text"].strip()
        words = len(t.split())
        key = re.sub(r"^[\d.\sIVXivx]+", "", t).strip(" .:：").lower()
        protected = key in HEADING_WORDS or bool(NUM_HEAD.match(t))
        bad = len(t) > 110 or t.endswith((".", "。", ",", "，", ";", "；"))
        if not bad and not protected and words <= 3:
            for c in captions:
                d = abs(c["y0"] - b["y0"])
                if d < 80 or (0 < c["y0"] - b["y0"] < 260):
                    bad = True
                    break
        if not bad and not protected and words <= 2 and b["x0"] > 0.35 * page_width:
            bad = True
        if not bad and captions and not protected and words <= 4 and \
                b["x0"] > left_margin + 30:
            bad = True
        if not bad and bi + 1 < len(blocks):
            nxt = blocks[bi + 1]["text"].strip()
            if nxt[:1].islower() or nxt[:1] in ",;:）)":
                bad = True
        if bad:
            b["kind"] = "body"


def build_blocks(lines, body_size, med_gap=None):
    """Merge consecutive lines into blocks; keep headings, captions and table rows apart.

    Heading decision is a score, not a single test: a 9pt bold caption and a 12pt
    bold section title must not be treated alike, and a page whose body text is
    8pt must not turn every 9pt line into a heading.
    """
    if med_gap is None:
        gaps = [lines[i]["y0"] - lines[i + 1]["y0"] for i in range(len(lines) - 1)]
        gaps = [g for g in gaps if 0 < g < 200]
        med_gap = statistics.median(gaps) if gaps else 12.0
    scores = []
    for i, ln in enumerate(lines):
        gap = (lines[i - 1]["y0"] - ln["y0"]) if i > 0 else med_gap
        nxt = lines[i + 1] if i + 1 < len(lines) else None
        scores.append(_heading_score(ln, body_size, gap, med_gap,
                                     lines[i - 1]["text"] if i > 0 else "", nxt))
    for ln, s in zip(lines, scores):
        ln["hscore"] = s
        ln["is_heading"] = s >= 4

    blocks = []
    for ln in lines:
        if not ln["text"].strip():
            continue
        prev = blocks[-1] if blocks else None
        continue_prev = False
        if prev and prev["kind"] != "heading" and not ln["is_heading"]:
            gap = prev["y_last"] - ln["y0"]
            continue_prev = (-2.0 <= gap <= max(1.55 * med_gap, 1.55 * ln["size"])) and \
                            abs(ln["size"] - prev["size"]) <= max(1.2, 0.22 * prev["size"])
            if continue_prev and CAPTION.match(ln["text"]):
                continue_prev = False
        if continue_prev:
            prev["lines"].append(ln)
            prev["y_last"] = ln["y0"]
            prev["y1"] = min(prev["y1"], ln["y1"])
            prev["x1"] = max(prev["x1"], ln["x1"])
            prev["size"] = max(prev["size"], ln["size"])
        else:
            blocks.append({
                "lines": [ln], "y_last": ln["y0"], "y0": ln["y0"], "y1": ln["y1"],
                "x0": ln["x0"], "x1": ln["x1"], "size": ln["size"],
                "kind": "heading" if ln["is_heading"] else
                        ("caption" if CAPTION.match(ln["text"]) else "body"),
            })
    for b in blocks:
        b["text"] = _assemble(b["lines"])
    return blocks


def _heading_score(ln, body_size, gap_before, med_gap, prev_text, next_line):
    t = ln["text"].strip()
    if not t:
        return -9
    score = 0
    size = ln["size"] or body_size or 10.0
    if body_size:
        if size >= body_size * 1.18:
            score += 3
        elif size >= body_size * 1.07:
            score += 2
        elif size <= body_size * 0.95:
            score -= 1
    if ln["bold"] and size >= (body_size or 10.0) * 0.98:
        score += 2
    key = re.sub(r"^[\d.\sIVXivx]+", "", t).strip(" .:：").lower()
    if key in HEADING_WORDS and len(t) <= 40:
        score += 3
    m = NUM_HEAD.match(t)
    if m and len(t) <= 100 and re.match(r"[A-Z\u4e00-\u9fff(]", m.group(2) or ""):
        score += 2
    if gap_before >= max(1.35 * med_gap, 1.35 * size):
        score += 1
    if next_line is not None and (next_line["size"] or 0) <= size * 1.02 and len(t) <= 90:
        score += 1
    if len(t) <= 70:
        score += 1
    # negative evidence: prose, captions and continuation lines are not headings
    if t.endswith((".", "。", ",", "，", ";", "；", ":")):
        score -= 4
    if len(t) > 130:
        score -= 4
    if re.match(r"^[a-z(]", t):
        score -= 2
    if CAPTION.match(t):
        score -= 4
    if prev_text.endswith((",", "，", "-", "and", "of", "the", "in")):
        score -= 2
    if re.match(r"^(the|this|we|these|our|a|an|it)\b", t, re.I):
        score -= 2
    return score



def _assemble(lines):
    out = ""
    for ln in lines:
        t = ln["text"].strip()
        if not out:
            out = t
        elif re.search(r"[\u3400-\u9fff]$", out):
            out += t
        elif out.endswith("-") and not out.endswith("--") and t[:1].islower():
            out = out[:-1] + t
        elif out.endswith(("-", "\u2014", "\u2013")) and re.match(r"^[a-z]", t):
            out = out[:-1] + t
        else:
            out += " " + t
    out = re.sub(r"\s{2,}", " ", out)
    return out.strip()


# -------------------------------------------------------------------- sections

def heading_level(text):
    t = text.strip()
    m = re.match(r"^(\d+)((?:\.\d+)*)\.?\s", t)
    if m:
        return 1 + m.group(2).count(".")
    m = re.match(r"^([IVX]+)\.?\s", t)
    if m:
        return 1
    return 1


def estimate_doc_body(pages):
    """Character-weighted modal font size over the whole document."""
    buckets = {}
    for pg in pages:
        for it in pg.items:
            if it["size"] <= 0:
                continue
            k = round(it["size"] * 2) / 2
            buckets[k] = buckets.get(k, 0) + len(it["text"])
    if not buckets:
        return 10.0
    return max(buckets.items(), key=lambda kv: kv[1])[0]


def build_sections(blocks, pages_of_block):
    """Sections follow the paper's own headings; pre-heading blocks become front matter."""
    sections = []
    front = []
    cur = None
    order = 0
    for b in blocks:
        if b["kind"] == "heading":
            order += 1
            cur = {"id": "sec:%02d" % order, "level": heading_level(b["text"]),
                   "title": b["text"], "heading_block": b["id"], "order": order,
                   "blocks": [b["id"]]}
            sections.append(cur)
            continue
        if cur is None:
            front.append(b["id"])
        else:
            cur["blocks"].append(b["id"])
    out = []
    for s in sections:
        pg = [pages_of_block[b] for b in s["blocks"] if b in pages_of_block]
        s["page_start"] = min(pg) if pg else None
        s["page_end"] = max(pg) if pg else None
        s["title_norm"] = re.sub(r"\s+", " ", s["title"]).strip()
        s["role"] = section_role(s["title_norm"])
        out.append(s)
    # anything after the reference list is back matter, whatever it calls itself
    seen_refs = False
    for s in out:
        if s["role"] == "references":
            seen_refs = True
        elif seen_refs and s["role"] == "body":
            s["role"] = "appendix"
    return out, front


def section_role(title):
    t = title.lower()
    if REF_HEAD.match(t):
        return "references"
    if re.match(r"^(appendix|supplementary|supplemental|附录)", t) or re.match(r"^[A-Z]\.\s", title):
        return "appendix"
    if re.match(r"^(acknowledg|致谢)", t):
        return "acknowledgment"
    if re.match(r"^(abstract|摘要)", t):
        return "abstract"
    return "body"


# ---------------------------------------------------------------------- spans

CUE_NUM = re.compile(r"(?<![\w.])(\d+(?:[.,]\d+)?)\s*(%|‰|percent|℃|K\b|km|m/s|s\b|ms\b|"
                     r"eV|keV|MeV|GeV|nm|µm|um|mm|kg|g\b|mg|mol|M\b|mM|µM|nM|pM|Hz|kHz|"
                     r"MHz|GHz|dB|Pa|kPa|MPa|GPa|V\b|mV|A\b|mA|W\b|kW|MW|J\b|kJ|cal|"
                     r"h\b|min\b|yr\b|years?|days?|hours?|times?\b|x\b|×)?")
SENT_SPLIT = re.compile(r"(?<=[.!?])[\"')\]]?\s+(?=[A-Z(\[\"\u201c])|(?<=[。！？；])")


def split_sentences(text):
    """Sentence split that keeps character offsets so anchors stay exact."""
    parts = []
    start = 0
    for m in SENT_SPLIT.finditer(text):
        end = m.start()
        if end - start >= 12:
            parts.append((start, end))
            start = m.end()
    if len(text) - start >= 1:
        parts.append((start, len(text)))
    # merge fragments that are too short to be meaningful anchors
    merged = []
    for s, e in parts:
        if merged and (e - s) < 25:
            merged[-1] = (merged[-1][0], e)
        else:
            merged.append((s, e))
    return merged


def build_spans(blocks, sections, pages_of_block, block_sec, uncertain_pages=()):
    spans = []
    n = 0
    for b in blocks:
        if b["kind"] == "heading" or b["id"] not in block_sec:
            continue
        text = b["text"]
        if len(text) < 8:
            continue
        for (s, e) in split_sentences(text):
            piece = text[s:e].strip()
            if len(piece) < 8:
                continue
            n += 1
            nums = [m.group(0).strip() for m in CUE_NUM.finditer(piece)]
            spans.append({
                "id": "s%04d" % n,
                "page": pages_of_block.get(b["id"]),
                "section": block_sec.get(b["id"], "sec:front"),
                "block": b["id"],
                "char": [s, e],
                "bbox": [round(b["x0"], 1), round(b["y0"], 1), round(b["x1"], 1), round(b["y1"], 1)],
                "chars": len(piece),
                "numbers": nums[:8],
                "text": piece,
                "sha1": sha1_8(piece),
                "order_uncertain": pages_of_block.get(b["id"]) in uncertain_pages,
            })
    return spans


# --------------------------------------------------------------------- quality

def lang_guess(text):
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    letters = sum(1 for ch in text if ch.isalpha())
    if letters == 0:
        return "unknown"
    if cjk / max(letters, 1) > 0.25:
        return "zh"
    return "en"


def quality_report(pages, spans, sections, doc_meta, errors, path):
    per_page_chars = [(p.number, sum(len(it["text"]) for it in p.items)) for p in pages]
    chars = [c for _, c in per_page_chars]
    med = statistics.median(chars) if chars else 0
    empty = [n for n, c in per_page_chars if c < 40]
    issues = []
    if med < 220:
        issues.append({"code": "sparse_text_layer", "pages": empty[:40],
                       "detail": "median %d chars/page; likely scanned or vector-outlined text" % med})
    if empty:
        issues.append({"code": "pages_without_text", "pages": empty,
                       "detail": "%d page(s) yielded almost no text" % len(empty)})
    ncols = [p.get("columns", 1) for p in doc_meta.get("page_layout", [])]
    if any(c == 2 for c in ncols):
        issues.append({"code": "two_column_reordered", "pages": [],
                       "detail": "two-column pages re-ordered left-then-right; verify long equations"})
    if not any(p.has_images for p in pages):
        issues.append({"code": "no_embedded_images", "pages": [],
                       "detail": "no raster images found; figures may be vector art or absent"})
    if len(pages) > 60:
        issues.append({"code": "overlong", "pages": [], "detail": "%d pages" % len(pages)})
    lang = lang_guess(" ".join(sp["text"] for sp in spans[:400]))
    if lang == "zh":
        issues.append({"code": "non_english_source", "pages": [],
                       "detail": "source language appears to be Chinese; keep original quotes, translate notes"})
    caps = [c for p in doc_meta.get("page_layout", []) for c in p.get("caption_text", [])]
    if caps and not any(p.has_images for p in pages):
        issues.append({"code": "captions_without_figure_objects", "pages": [],
                       "detail": "%d caption(s) but no extractable image object; figure content not verifiable" % len(caps)})
    status = "ok"
    if med < 220 or len(empty) > max(1, len(pages) // 3):
        status = "degraded"
    return {
        "pages": len(pages),
        "chars_per_page_median": int(med),
        "pages_without_text": empty,
        "language": lang,
        "status": status,
        "issues": issues,
        "backend_errors": errors,
    }


# ------------------------------------------------------------------------ main

def main(argv=None):
    ap = argparse.ArgumentParser(description="PDF -> anchored docmodel.json")
    ap.add_argument("--pdf", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--backend", default=None,
                    choices=["fitz", "pdfplumber", "poppler", "pypdf"])
    ap.add_argument("--max-pages", type=int, default=200)
    ap.add_argument("--no-spans", action="store_true", help="skeleton only, skip sentence spans")
    args = ap.parse_args(argv)

    if not os.path.exists(args.pdf):
        print(json.dumps({"status": "error", "code": "missing_pdf", "detail": args.pdf}))
        return 3
    try:
        pages, meta, errors = load_pages(args.pdf, args.backend)
    except DocError as e:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump({"status": "unreadable", "code": e.code, "detail": e.detail,
                       "source": {"path": args.pdf, "sha256": sha256_file(args.pdf)}},
                      f, ensure_ascii=False, indent=1)
        print(json.dumps({"status": "unreadable", "code": e.code, "detail": e.detail}))
        return 2

    pages = pages[: args.max_pages]
    doc_body = estimate_doc_body(pages)
    blocks_all, layout, pages_of_block, block_sec = [], [], {}, {}
    rotated_skipped = []
    uncertain_pages = []
    for pg in pages:
        body = doc_body
        lines, ncols, nrot, uncertain = layout_page(pg, meta.get("real_boxes", True))
        if uncertain:
            uncertain_pages.append(pg.number)
        blocks = build_blocks(lines, body)
        demote_pseudo_headings(blocks, pg.width)
        if nrot > 6:
            rotated_skipped.append(pg.number)
        for i, b in enumerate(blocks):
            b["id"] = "p%db%d" % (pg.number, i)
            b["page"] = pg.number
            b["size"] = round(b["size"], 2)
            for k in ("x0", "y0", "x1", "y1"):
                b[k] = round(b[k], 1)
            pages_of_block[b["id"]] = pg.number
        blocks_all.extend(blocks)
        layout.append({
            "page": pg.number, "width": round(pg.width, 1), "height": round(pg.height, 1),
            "columns": ncols, "body_size": round(body, 2),
            "rotated_spans_skipped": nrot, "reading_order_uncertain": uncertain,
            "blocks": [{"id": b["id"], "kind": b["kind"], "text": b["text"][:120]} for b in blocks],
            "caption_text": [b["text"][:120] for b in blocks if b["kind"] == "caption"],
        })

    sections, front_ids = build_sections(blocks_all, pages_of_block)
    # assign every block to the section that contains it
    for s in sections:
        for bid in s["blocks"]:
            block_sec[bid] = s["id"]
    spans = [] if args.no_spans else build_spans(blocks_all, sections, pages_of_block,
                                                 block_sec, set(uncertain_pages))
    doc_meta = {"page_layout": layout, "title": meta.get("title", "")}
    if rotated_skipped:
        q_extra = {"code": "rotated_labels_skipped",
                   "pages": rotated_skipped,
                   "detail": "rotated figure/axis labels dropped from the text flow (%d page(s))" % len(rotated_skipped)}
    q = quality_report(pages, spans, sections, doc_meta, errors, args.pdf)
    if rotated_skipped:
        q["issues"].append(q_extra)
    if uncertain_pages:
        q["issues"].append({"code": "reading_order_uncertain", "pages": uncertain_pages,
                            "detail": "layout suggests columns but the gutter is not stable; "
                                      "text order on these pages may interleave columns"})

    title_guess = ""
    for b in blocks_all[:10]:
        if b["size"] >= doc_body * 1.22 and len(b["text"]) > 10:
            title_guess = b["text"]
            break
    block_index = {b["id"]: b for b in blocks_all}

    model = {
        "schema": "docanchor/docmodel/1.0",
        "doc_id": "sha256:" + sha256_file(args.pdf)[:16],
        "source": {"path": os.path.abspath(args.pdf), "bytes": os.path.getsize(args.pdf),
                   "pages": len(pages), "backend": meta.get("backend"),
                   "real_boxes": bool(meta.get("real_boxes", True))},
        "meta": {"title_guess": title_guess or meta.get("title", ""),
                 "embedded_title": meta.get("title", ""),
                 "language": q["language"]},
        "quality": q,
        "front_matter": [{"id": i, "page": block_index[i]["page"], "text": block_index[i]["text"]}
                         for i in front_ids if i in block_index],
        "sections": [{k: s[k] for k in ("id", "order", "level", "title", "title_norm", "role",
                                        "page_start", "page_end", "heading_block")}
                     | {"block_count": len(s["blocks"]),
                        "char_count": sum(len(block_index[b]["text"]) for b in s["blocks"]
                                          if b in block_index)}
                     for s in sections],
        "blocks": [{"id": b["id"], "page": b["page"], "kind": b["kind"], "size": b["size"],
                    "bbox": [b["x0"], b["y0"], b["x1"], b["y1"]], "text": b["text"]}
                   for b in blocks_all],
        "spans": spans,
        "stats": {"blocks": len(blocks_all), "sections": len(sections), "spans": len(spans),
                  "body_size": doc_body},
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(model, f, ensure_ascii=False, indent=1)
    print(json.dumps({"status": q["status"], "pages": len(pages), "sections": len(sections),
                      "spans": len(spans), "language": q["language"],
                      "issues": [i["code"] for i in q["issues"]],
                      "out": os.path.abspath(args.out)}, ensure_ascii=False))
    return 0 if q["status"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
