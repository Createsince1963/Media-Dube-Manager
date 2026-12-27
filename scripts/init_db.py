# -*- coding: utf-8 -*-
"""init_db.py — Datenbank initialisieren (Migrationen ausführen).

Aufruf vom Projektstamm:
    python scripts/init_db.py [--db PFAD]

Idempotent: bereits angewandte Migrationen werden übersprungen.
Danach befüllt das Dashboard (http://127.0.0.1:8090) die Kennzahlen.
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.paths import ApplicationPaths  # noqa: E402
from app.database.connection import connect, backup_db  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default="", help="DB-Pfad (Default: data/app.db)")
    a = ap.parse_args()

    paths = ApplicationPaths.auto()
    paths.ensure_dirs()
    db_path = a.db or paths.db_path
    con = connect(db_path)
    tables = [r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    versions = [r[0] for r in con.execute(
        "SELECT version FROM schema_migrations ORDER BY version")]
    print(f"DB: {db_path}")
    print(f"Tabellen: {len(tables)}")
    for t in tables:
        print(f"  - {t}")
    print(f"Migrationen: {versions}")
    mode = con.execute("PRAGMA journal_mode").fetchone()[0]
    print(f"journal_mode: {mode}")
    con.close()


if __name__ == "__main__":
    main()