#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Bundle entrypoint: reproduce the example run end to end.

Two modes, same output shape:

  python src/reproduce.py                 offline self-test (default)
        Uses the frozen docmodel in execution/fixtures/, so it runs with no
        network, no PDF and no third-party packages. This is what a reviewer
        can run to see the verifier and the contract binding work.

  python src/reproduce.py --pdf paper.pdf full pipeline
        Extracts anchors from a real PDF first, then finalises.

Both write execution/results/{run.log,result.json,notes.json,notes.md,summary.json}
and exit 0. A failure at any stage is reported in summary.json and exits non-zero;
nothing is invented to fill the gap.
"""
import json
import os
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
WORK = os.path.join(ROOT, "execution", "work")
RES = os.path.join(ROOT, "execution", "results")
FIX = os.path.join(ROOT, "execution", "fixtures")


def run(args, log):
    t0 = time.time()
    p = subprocess.run([sys.executable] + args, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    shown = " ".join(os.path.relpath(a, ROOT) if os.path.isabs(a) and a.startswith(ROOT) else a
                     for a in args)
    log.write("$ python %s\n%s%s(exit %d, %.1fs)\n" % (
        shown, p.stdout.strip() + "\n" if p.stdout.strip() else "",
        p.stderr.strip()[-800:] + "\n" if p.stderr.strip() else "", p.returncode,
        time.time() - t0))
    log.flush()
    return p.returncode, p.stdout


def arg(name):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else None


def main():
    pdf = arg("--pdf") or os.environ.get("DOCANCHOR_PDF")
    os.makedirs(WORK, exist_ok=True)
    os.makedirs(RES, exist_ok=True)
    case = os.path.join(WORK, "case_run.json")

    with open(os.path.join(RES, "run.log"), "w", encoding="utf-8") as log:
        log.write("docanchor reproduce | python %s | %s\n"
                  % (sys.version.split()[0], "pdf mode" if pdf else "offline self-test"))

        if pdf:
            with open(os.path.join(FIX, "case.json"), encoding="utf-8") as f:
                c = json.load(f)
            c["materials"] = [{"path": os.path.abspath(pdf), "type": "pdf"}]
            with open(case, "w", encoding="utf-8") as f:
                json.dump(c, f, ensure_ascii=False, indent=1)
            rc, _ = run([os.path.join(SCRIPTS, "run_case.py"), "prep",
                         "--case", case, "--work", WORK], log)
            if rc != 0:
                json.dump({"status": "failed", "stage": "prep"},
                          open(os.path.join(RES, "summary.json"), "w", encoding="utf-8"))
                return 1
        else:
            # frozen anchors from the recorded run: no PDF, no extraction step
            shutil.copyfile(os.path.join(FIX, "docmodel.json"), os.path.join(WORK, "docmodel.json"))
            shutil.copyfile(os.path.join(FIX, "case.json"), case)
            log.write("offline self-test: using execution/fixtures/docmodel.json "
                      "(frozen anchors from the recorded extraction); no PDF needed\n")

        notes = os.path.join(WORK, "notes.json")
        if not os.path.exists(notes):
            shutil.copyfile(os.path.join(FIX, "notes.json"), notes)
            log.write("seeded notes.json from execution/fixtures/notes.json (demo notes)\n")

        rc, out = run([os.path.join(SCRIPTS, "run_case.py"), "finalize", "--case", case,
                       "--work", WORK, "--out-dir", RES], log)
        parsed = {}
        for line in reversed(out.strip().splitlines()):
            try:
                parsed = json.loads(line)
                break
            except ValueError:
                continue
        summary = {"status": "ok" if rc == 0 else "partial",
                   "mode": "pdf" if pdf else "offline_fixture",
                   "verify": parsed.get("verify"), "unmapped": parsed.get("unmapped"),
                   "contract_fields": parsed.get("contract_fields")}
        json.dump(summary, open(os.path.join(RES, "summary.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
        log.write("wrote results/result.json\n")
        log.write("wrote results/notes.md\n")
        log.write("verify=%s unmapped=%s\n" % (summary["verify"], summary["unmapped"]))
    print(json.dumps({"status": summary["status"], "verify": summary["verify"],
                      "results": RES}, ensure_ascii=False))
    return 0 if summary["status"] == "ok" else 2


if __name__ == "__main__":
    sys.exit(main())
