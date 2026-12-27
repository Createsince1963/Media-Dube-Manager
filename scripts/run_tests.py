# -*- coding: utf-8 -*-
"""Test-Runner: pytest (tests/pytest_env) + GUI-Stack (PySide6/Pillow/numpy
aus dem @Runtime-Python) in EINEM Prozess.

Nutzt:  python scripts/run_tests.py [pytest-Argumente …]
Der @Runtime-Python 3.13 ist abwärtskompatibel zum pytest_env (reines Python).
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYTEST_ENV = ROOT / "tests" / "pytest_env"

CANDIDATE_RUNTIMES = (
    r"D:\@AI Tools\@Runtime\python\python.exe",
    r"D:\@AI Tools\@Runtime\bin\python.exe",
)


def runtime_python() -> str:
    for cand in CANDIDATE_RUNTIMES:
        if Path(cand).exists():
            return cand
    return sys.executable


def main(argv: list[str]) -> int:
    py = runtime_python()
    code = (
        "import sys;"
        f"sys.path.insert(0, r'{PYTEST_ENV}');"
        f"sys.path.insert(0, r'{ROOT}');"
        "from _pytest.config import main as pmain;"
        "sys.exit(pmain(sys.argv[1:]))"
    )
    env = dict(os.environ)
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    print(f">> {py}  tests  {len(argv)} args", file=sys.stderr, flush=True)
    # -u: unbuffered (Subprocess stirbt bei Exit 127 mitten in der Assertion —
    # sonst verlorene Ausgabe); Exit-Code im Report (127/139 = Qt-Abort, kein
    # pytest-Code).
    rc = subprocess.call([py, "-u", "-c", code, *argv], env=env,
                         cwd=str(ROOT))
    print(f"## exit={rc}"
          + ("  (127/139/3221225477/3221226505: Qt-Abort — pytest-Summary "
             "evtl. unvollständig; 0xC0000409 = STATUS_STACK_BUFFER_OVERRUN "
             "beim Interpreter-Shutdown, kosmetisch)"
             if rc in (127, 139, 3221225477, 3221226505) else ""),
          file=sys.stderr, flush=True)
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))