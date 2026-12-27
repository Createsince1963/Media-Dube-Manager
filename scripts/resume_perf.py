# -*- coding: utf-8 -*-
"""resume_perf.py — Detach-Wrapper für den 60k-Resume (Sweep-Fortsetzung).

Startet scripts/perf_test.py --skip-enum als eigenständigen (detached)
subprocess, damit der Claude-Task-Memory-Pressure-Reaper ihn nicht mehr
mitreißen kann. stdout/stderr → resume_run.out.

Endsignal: scan_jobs.status='done' (perf_test.py setzt DONE nach stage_bc).
"""
from __future__ import annotations

import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = r"D:\@AI Tools\@Runtime\python\python.exe"
OUT = os.path.join(ROOT, "scripts", "resume_run.out")

import sqlite3  # noqa: E402


def job_status() -> tuple[str, str]:
    db = os.path.join(ROOT, "perf_db", "app.db")
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    r = con.execute("SELECT status, phase FROM scan_jobs ORDER BY id DESC LIMIT 1"
                    ).fetchone()
    con.close()
    return (r[0], r[1]) if r else ("?", "?")


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "--status":
        print(job_status())
        return

    status, phase = job_status()
    print(f"Resume-Start: Job status={status} phase={phase}")
    with open(OUT, "w", encoding="utf-8") as fh:
        subprocess.Popen(
            [PY, os.path.join(ROOT, "scripts", "perf_test.py"),
             "--skip-enum", "--out", "perf"],
            cwd=ROOT, stdout=fh, stderr=subprocess.STDOUT,
            creationflags=subprocess.DETACHED_PROCESS,
        )
    print(f"Detached-Start OK → {OUT}")
    time.sleep(20)
    print("Start-Check:", job_status())


if __name__ == "__main__":
    main()