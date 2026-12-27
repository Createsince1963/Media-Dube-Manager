# -*- coding: utf-8 -*-
"""SQLite-Verbindung: WAL, PRAGMAs, Migration-Runner.

Nutzung:
    con = open_db(paths.db_path)          # verbindet + migriert
Fremdzugriff (GUI-Threads) über eigene Verbindungen pro Thread —
`open_db` ist thread-beliebig; Repos akzeptieren eine Connection.
"""
from __future__ import annotations

import os
import sqlite3

MIGRATIONS_PKG_DIR = os.path.join(os.path.dirname(__file__), "migrations")

PRAGMAS = (
    "PRAGMA journal_mode=WAL",
    "PRAGMA synchronous=NORMAL",
    "PRAGMA busy_timeout={busy}",
    "PRAGMA foreign_keys=ON",
    "PRAGMA temp_store=MEMORY",
    "PRAGMA cache_size=-64000",   # 64 MiB
    "PRAGMA mmap_size=268435456",  # 256 MiB
)


def connect(db_path: str, busy_timeout_ms: int = 5000,
            migrations_dir: str = MIGRATIONS_PKG_DIR) -> sqlite3.Connection:
    """Verbindung + PRAGMAs + Migrationen. Legt Verzeichnis an."""
    os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
    con = sqlite3.connect(db_path, timeout=busy_timeout_ms / 1000.0)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute(f"PRAGMA busy_timeout={busy_timeout_ms}")
    con.execute("PRAGMA synchronous=NORMAL")
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA temp_store=MEMORY")
    con.execute("PRAGMA cache_size=-64000")
    con.execute("PRAGMA mmap_size=268435456")
    run_migrations(con, migrations_dir)
    return con


def run_migrations(con: sqlite3.Connection,
                   migrations_dir: str = MIGRATIONS_PKG_DIR) -> int:
    """Alle anwendbaren Migrations ausführen; gibt Anzahl neuer zurück.

    Version = numerischer Präfix (0001, 0002 …); Dateinamen mit
    Buchstaben-Suffix (0002a, 0002b) teilen sich die Major-Version und
    werden je Datei in eigener Transaktion ausgeführt (ALTER-Tabelle).
    """
    con.execute("""CREATE TABLE IF NOT EXISTS schema_migrations (
        version INTEGER PRIMARY KEY,
        applied_at TEXT NOT NULL DEFAULT (datetime('now')))""")
    done = {r[0] for r in con.execute("SELECT version FROM schema_migrations")}
    applied = 0
    files = sorted(f for f in os.listdir(migrations_dir)
                   if f.endswith(".sql") and f[:4].isdigit())
    seen: set[str] = set()
    for fname in files:
        if fname[4].isalpha():
            prefix = fname[:5]
        else:
            prefix = fname[:4]
        if prefix in seen:
            continue        # je Datei nur einmal (0002a/b/c = 3 Dateien)
        seen.add(prefix)
        version = int(prefix.rstrip("abcdefghijklmnopqrstuvwxyz"))
        if version in done:
            continue
        with open(os.path.join(migrations_dir, fname), encoding="utf-8") as f:
            sql = f.read()
        with con:  # je Migration eine Transaktion (executescript committet
                    # intern; der Version-INSERT läuft in derselben
                    # with-Transaktion — Review F-18: kein Crash-Fenster
                    # zwischen "Schema da" und "Version notiert")
            con.executescript(sql)
            con.execute(
                "INSERT OR IGNORE INTO schema_migrations (version) VALUES (?)",
                (version,))
        applied += 1
    return applied


def backup_db(con: sqlite3.Connection, target_path: str) -> str:
    """Sichere Backup via VACUUM INTO (läuft nebenbei, kein Lock-Problem).

    VACUUM INTO wirft bei offener Transaktion — vorher committen (Review F-17).
    """
    if os.path.isfile(target_path):
        os.remove(target_path)
    if con.in_transaction:
        con.commit()
    con.execute("VACUUM INTO ?", (target_path,))
    return target_path

def backup_database(con, folder: str) -> str:
    """Consistent copy of the open database. Returns the new file."""
    import os
    import sqlite3
    from datetime import datetime
    os.makedirs(folder, exist_ok=True)
    target = os.path.join(
        folder, datetime.now().strftime("app_%Y%m%d_%H%M%S_%f.db"))
    copy = sqlite3.connect(target)
    try:
        con.backup(copy)
    finally:
        copy.close()
    return target
