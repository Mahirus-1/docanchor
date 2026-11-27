#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Reproduce the example run end to end (entrypoint for the ARM bundle).

Steps: build a demo case -> prep (extract + evidence) -> finalize (verify + bind).
Writes results/run.log and results/summary.json next to this file.
"""
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPTS = os.path.join(ROOT, "scripts")
WORK = os.path.join(ROOT, "execution", "work")
RES = os.path.join(ROOT, "execution", "results")


def run(args, log):
    t0 = time.time()
    p = subprocess.run([sys.executable] + args, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    line = "$ python %s\n%s%s(exit %d, %.1fs)\n" % (
        " ".join(os.path.relpath(a, ROOT) if os.path.isabs(a) and a.startswith(ROOT) else a
                 for a in args),
        p.stdout[-4000:], p.stderr[-1000:] if p.returncode else "", p.returncode, time.time() - t0)
    log.write(line)
    log.flush()
    return p.returncode, p.stdout


def main():
    pdf = None
    if "--pdf" in sys.argv:
        pdf = sys.argv[sys.argv.index("--pdf") + 1]
    pdf = pdf or os.environ.get("DOCANCHOR_PDF")
    os.makedirs(WORK, exist_ok=True)
    os.makedirs(RES, exist_ok=True)
    case = os.path.join(ROOT, "assets", "example", "example_case.json")
    if pdf:
        with open(case, encoding="utf-8") as f:
            c = json.load(f)
        c["materials"] = [{"path": os.path.abspath(pdf), "type": "pdf"}]
        case = os.path.join(WORK, "case_run.json")
        os.makedirs(WORK, exist_ok=True)
        json.dump(c, open(case, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    with open(os.path.join(RES, "run.log"), "w", encoding="utf-8") as log:
        log.write("docanchor reproduce | python %s\n" % sys.version.split()[0])
        rc, _ = run([os.path.join(SCRIPTS, "run_case.py"), "prep", "--case", case, "--work", WORK], log)
        if rc != 0:
            json.dump({"status": "failed", "stage": "prep"}, open(os.path.join(RES, "summary.json"), "w"))
            return 1
        notes = os.path.join(WORK, "notes.json")
        shutil_src = os.path.join(ROOT, "assets", "example", "example_notes.json")
        if not os.path.exists(notes):
            import shutil
            shutil.copyfile(shutil_src, notes)
            log.write("seeded notes.json from assets/example/example_notes.json (demo)\n")
        rc, out = run([os.path.join(SCRIPTS, "run_case.py"), "finalize", "--case", case,
                       "--work", WORK, "--out-dir", RES], log)
        summary = {"status": "ok" if rc == 0 else "partial", "prep": "ok",
                   "finalize": json.loads(out.strip().splitlines()[-1]) if out.strip() else {}}
        json.dump(summary, open(os.path.join(RES, "summary.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
        log.write("wrote results/summary.json and wrote results/result.json\n")
    print(json.dumps({"status": "ok", "results": RES}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
