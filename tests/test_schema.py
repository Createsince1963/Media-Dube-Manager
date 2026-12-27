# -*- coding: utf-8 -*-
"""Schema/Migrationen (Pflicht-Test): 13 Tabellen, Indizes, PRAGMAs,
0001+0002a/b/c, Idempotenz, FK-Cascade, Backup.

Soll-Verhalten:
  - ``connect()`` auf frischer DB legt ``schema_migrations`` an und wendet
    alle Migrations an → 13 Tabellen (12 aus 0001 + schema_migrations),
    18 Indizes (16 normal + 2 unique) aus 0001_init.sql.
  - 0002a/b/c teilen sich Major-Version 2 (Datei-Suffix a/b/c) und ergänzen
    sources um file_count / byte_count / last_scan_job_id.
  - Zweiter Lauf: 0 neue Migrationen (Idempotenz), Schema stabil.
  - PRAGMAs: WAL, foreign_keys=ON, busy_timeout gesetzt.
  - FK: media_files.source_id → sources.id (ON DELETE CASCADE).
  - backup_db: VACUUM INTO erzeugt eine lauffähige Kopie.
"""
from __future__ import annotations

import os
import sqlite3

import pytest

from app.database.connection import (MIGRATIONS_PKG_DIR, backup_db, connect,
                                     run_migrations)

EXPECTED_TABLES = {
    "application_settings", "duplicate_groups", "duplicate_members",
    "file_hashes", "lsh_bands", "media_files", "media_metadata",
    "perceptual_hashes", "scan_errors", "scan_jobs", "schema_migrations",
    "sources", "user_decisions",
}


def _tables(con: sqlite3.Connection) -> set[str]:
    return {r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}


def _indexes(con: sqlite3.Connection) -> list[str]:
    return [r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='index' "
        "AND name LIKE 'idx_%' ORDER BY name")]


class TestMigration:
    def test_fresh_migration_creates_13_tables(self, tmp_path):
        """Frische DB: connect() migriert → genau die 13 Soll-Tabellen."""
        db = os.path.join(str(tmp_path), "data", "app.db")
        con = connect(db)
        try:
            assert _tables(con) == EXPECTED_TABLES
            assert len(_tables(con)) == 13
        finally:
            con.close()

    def test_indexes_from_0001(self, tmp_path):
        """0001 definiert 18 Indizes (16 normal + 2 unique), 0003 einen
        Performance-Index (idx_filehash_size) → insgesamt 19."""
        db = os.path.join(str(tmp_path), "app.db")
        con = connect(db)
        try:
            idx = _indexes(con)
            # 0001: 18; 0002a/b/c: keine; 0003: idx_filehash_size (Review F-6).
            assert len(idx) == 19, idx
            for needed in ("idx_sources_root", "idx_sources_serial",
                           "idx_media_source", "idx_media_size",
                           "idx_media_kind", "idx_filehash_sha",
                           "idx_phash_phash", "idx_lsh_band",
                           "idx_groups_cat", "idx_groups_fingerprint",
                           "idx_members_file", "idx_jobs_source",
                           "idx_errors_stage", "idx_decisions_group",
                           "idx_decisions_file", "idx_media_source_rel",
                           "idx_filehash_size"):
                assert needed in idx, needed
        finally:
            con.close()

    def test_schema_migrations_versions(self, tmp_path):
        """schema_migrations: Versionen 1, 2, 3 (0002a/b/c teilen Version 2,
        eine Zeile je Major-Version; 0003 = Performance-Indizes)."""
        db = os.path.join(str(tmp_path), "app.db")
        con = connect(db)
        try:
            vers = [r[0] for r in con.execute(
                "SELECT version FROM schema_migrations ORDER BY version")]
            assert vers == [1, 2, 3]
        finally:
            con.close()

    def test_second_run_applies_nothing(self, tmp_path):
        """Idempotenz: zweiter connect auf derselben DB → 0 neue Migrationen,
        Schema unverändert."""
        db = os.path.join(str(tmp_path), "app.db")
        con = connect(db)
        try:
            before = _tables(con)
        finally:
            con.close()
        con2 = connect(db)
        try:
            n = run_migrations(con2)
            assert n == 0
            assert _tables(con2) == before
        finally:
            con2.close()

    def test_0002_columns_exist(self, tmp_path):
        """0002a/b/c: sources hat file_count/byte_count/last_scan_job_id
        (Defaults 0/0/NULL)."""
        db = os.path.join(str(tmp_path), "app.db")
        con = connect(db)
        try:
            cols = {r[1] for r in con.execute("PRAGMA table_info(sources)")}
            assert {"file_count", "byte_count", "last_scan_job_id"} <= cols
            con.execute("INSERT INTO sources (label, root_path) "
                        "VALUES ('S', '/x')")
            con.commit()
            r = con.execute("SELECT file_count, byte_count, last_scan_job_id "
                            "FROM sources").fetchone()
            assert (r[0], r[1], r[2]) == (0, 0, None)
        finally:
            con.close()

    def test_pragmas(self, tmp_path):
        """connect() setzt: journal_mode=WAL, foreign_keys=ON,
        busy_timeout > 0."""
        db = os.path.join(str(tmp_path), "app.db")
        con = connect(db)
        try:
            assert con.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
            assert con.execute("PRAGMA foreign_keys").fetchone()[0] == 1
            assert int(con.execute("PRAGMA busy_timeout").fetchone()[0]) > 0
        finally:
            con.close()

    def test_migrations_dir_has_all_files(self):
        """Migrations-Verzeichnis: 0001 + 0002a/b/c + 0003 (5 SQL-Dateien)."""
        files = sorted(f for f in os.listdir(MIGRATIONS_PKG_DIR)
                       if f.endswith(".sql") and f[:4].isdigit())
        assert files == ["0001_init.sql", "0002a_source_file_count.sql",
                         "0002b_source_byte_count.sql",
                         "0002c_source_last_job.sql",
                         "0003_perf_indexes.sql"]


class TestConstraints:
    def test_fk_media_files_source(self, tmp_path):
        """FK-Constraint: media_files mit fremder source_id → IntegrityError;
        DELETE sources → media_files verschwinden (CASCADE)."""
        db = os.path.join(str(tmp_path), "app.db")
        con = connect(db)
        try:
            with pytest.raises(sqlite3.IntegrityError):
                con.execute(
                    "INSERT INTO media_files (source_id, rel_path, full_path,"
                    " kind, size, mtime) VALUES (999, 'x.png', '/v/x.png',"
                    " 'image', 1, 0.0)")
            con.execute("INSERT INTO sources (label, root_path) "
                        "VALUES ('S', '/s')")
            sid = int(con.execute("SELECT last_insert_rowid()").fetchone()[0])
            con.execute(
                "INSERT INTO media_files (source_id, rel_path, full_path,"
                " kind, size, mtime) VALUES (?,?, '/v/a.png', 'image', 1, 0.0)",
                (sid, "a.png"))
            con.commit()
            assert con.execute("SELECT COUNT(*) FROM media_files")\
                .fetchone()[0] == 1
            con.execute("DELETE FROM sources WHERE id=?", (sid,))
            con.commit()
            assert con.execute("SELECT COUNT(*) FROM media_files")\
                .fetchone()[0] == 0
        finally:
            con.close()

    def test_backup_db_vacuum_into(self, tmp_path):
        """backup_db: VACUUM INTO erzeugt lauffähige Kopie (13 Tabellen).
        Vorher commit(), sonst "cannot VACUUM from within a transaction"."""
        db = os.path.join(str(tmp_path), "app.db")
        con = connect(db)
        try:
            con.commit()  # Migrationen committen, sonst läuft VACUUM INTO in
            # offener Transaktion
            target = os.path.join(str(tmp_path), "backup.db")
            backup_db(con, target)
            assert os.path.isfile(target)
            con2 = sqlite3.connect(target)
            try:
                assert len(_tables(con2)) == 13
            finally:
                con2.close()
        finally:
            con.close()