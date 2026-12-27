# -*- coding: utf-8 -*-
"""Repositories — der DB-Contract für Scanner, Duplikate, GUI.

Alle Klassen nehmen eine sqlite3.Connection (aus connection.open_db).
Kein SQL außerhalb dieses Moduls (GUI liest über Repos).
Paging via LIMIT/OFFSET; Volllisten nur iterativ (yield).
"""
from __future__ import annotations

import os
import sqlite3
from typing import Iterator

from app.duplicates.scoring import select_original
from app.core.models import (
    MediaFile, MediaKind, FileStatus, Source, ScanJob,
    ScanStatus, ScanPhase, DuplicateGroup, DuplicateCategory,
    DecisionKind,
)
from app.organize.scans import active_clause, scan_clause


def _u64_to_i64(v: int) -> int:
    """Unsigned 64-Bit → signed (SQLite-INTEGER-Range)."""
    v &= 0xFFFFFFFFFFFFFFFF
    return v - 0x10000000000000000 if v >= 0x8000000000000000 else v


def _i64_to_u64(v: int) -> int:
    return v & 0xFFFFFFFFFFFFFFFF


def _row_to_file(r: sqlite3.Row) -> MediaFile:
    return MediaFile(
        id=r["id"], source_id=r["source_id"], rel_path=r["rel_path"],
        full_path=r["full_path"], kind=MediaKind(r["kind"]), size=r["size"],
        mtime=r["mtime"], width=r["width"], height=r["height"],
        duration_s=r["duration_s"], status=FileStatus(r["status"]),
        first_seen_job=r["first_seen_job"], last_scan_job=r["last_scan_job"],
        thumb_key=r["thumb_key"],
    )


class SourceRepo:
    def __init__(self, con: sqlite3.Connection) -> None:
        self.con = con

    def add(self, label: str, root_path: str, volume_serial: int = 0,
            volume_label: str = "", priority: int = 1) -> int:
        cur = self.con.execute(
            "INSERT INTO sources (label, root_path, volume_serial, volume_label, priority)"
            " VALUES (?,?,?,?,?)",
            (label, root_path, volume_serial, volume_label, priority))
        self.con.commit()
        return int(cur.lastrowid)

    def get(self, source_id: int) -> Source | None:
        r = self.con.execute("SELECT * FROM sources WHERE id=?", (source_id,)).fetchone()
        return self._to_source(r) if r else None

    def get_by_root(self, root_path: str) -> Source | None:
        r = self.con.execute(
            "SELECT * FROM sources WHERE lower(root_path)=lower(?)", (root_path,)).fetchone()
        return self._to_source(r) if r else None

    def find_by_identity(self, serial: int, label: str,
                         exclude_root: str = "") -> Source | None:
        """Wieder-Anbindung nach Laufwerksbuchstaben-Wechsel."""
        r = self.con.execute(
            "SELECT * FROM sources WHERE volume_serial=? AND volume_label=?"
            " AND lower(root_path) != lower(?) ORDER BY id LIMIT 1",
            (serial, label, exclude_root)).fetchone()
        return self._to_source(r) if r else None

    def list_all(self) -> list[Source]:
        return [self._to_source(r) for r in
                self.con.execute("SELECT * FROM sources ORDER BY priority, id")]

    def list_active(self) -> list[Source]:
        return [self._to_source(r) for r in
                self.con.execute(
                    "SELECT * FROM sources WHERE active=1 ORDER BY priority, id")]

    def update_counts(self, source_id: int, file_count: int, byte_count: int) -> None:
        self.con.execute(
            "UPDATE sources SET file_count=?, byte_count=? WHERE id=?",
            (file_count, byte_count, source_id))
        self.con.commit()

    def set_root(self, source_id: int, new_root: str,
                 serial: int = 0, label: str = "") -> None:
        self.con.execute(
            "UPDATE sources SET root_path=?, volume_serial=?, volume_label=? WHERE id=?",
            (new_root, serial, label, source_id))
        self.con.commit()

    def set_active(self, source_id: int, active: bool) -> None:
        self.con.execute("UPDATE sources SET active=? WHERE id=?",
                         (1 if active else 0, source_id))
        self.con.commit()

    def delete(self, source_id: int) -> None:
        groups = GroupRepo(self.con)
        affected = groups.ids_for_source(source_id)
        with self.con:
            self.con.execute("DELETE FROM sources WHERE id=?", (source_id,))
        groups.prune(affected)

    def reset_results(self, source_id: int | None = None) -> int:
        """Forget the scan results of one source (None = all). The source
        itself and the files on disk stay. Returns the number of records."""
        groups = GroupRepo(self.con)
        ids = ([source_id] if source_id is not None
               else [s.id for s in self.list_all()])
        removed = 0
        for sid in ids:
            affected = groups.ids_for_source(sid)
            with self.con:
                self.con.execute(
                    "DELETE FROM scan_errors WHERE file_id IN"
                    " (SELECT id FROM media_files WHERE source_id=?)", (sid,))
                removed += self.con.execute(
                    "DELETE FROM media_files WHERE source_id=?",
                    (sid,)).rowcount
            groups.prune(affected)
            self.update_counts(sid, 0, 0)
        if source_id is None:
            with self.con:
                self.con.execute("DELETE FROM scan_errors")
                self.con.execute("DELETE FROM duplicate_groups")
        return removed

    def _to_source(self, r: sqlite3.Row) -> Source:
        keys = r.keys()
        return Source(
            id=r["id"], label=r["label"], root_path=r["root_path"],
            volume_serial=r["volume_serial"], volume_label=r["volume_label"],
            priority=r["priority"], active=bool(r["active"]),
            file_count=r["file_count"] if "file_count" in keys else 0,
            byte_count=r["byte_count"] if "byte_count" in keys else 0,
            last_scan_job_id=(r["last_scan_job_id"]
                              if "last_scan_job_id" in keys else None))


class MediaRepo:
    def __init__(self, con: sqlite3.Connection) -> None:
        self.con = con

    # ---------------------------------------------------------------- Scan-Insert
    def upsert(self, source_id: int, rel_path: str, full_path: str,
               kind: MediaKind, size: int, mtime: float,
               job_id: int | None = None) -> tuple[int, bool, bool]:
        """(file_id, is_new, size_changed). Existiert: size/mtime aktualisieren
        wenn geändert (→ Re-Hash nötig)."""
        r = self.con.execute(
            "SELECT id, size, mtime, status, last_scan_job FROM media_files"
            " WHERE source_id=? AND rel_path=?", (source_id, rel_path)).fetchone()
        if r is None:
            cur = self.con.execute(
                "INSERT INTO media_files (source_id, rel_path, full_path, kind, size,"
                " mtime, status, first_seen_job, last_scan_job) VALUES (?,?,?,?,?,?,?,?,?)",
                (source_id, rel_path, full_path, kind.value, size, mtime,
                 FileStatus.PRESENT.value, job_id, job_id))
            return int(cur.lastrowid), True, True
        changed = (r["size"] != size) or (abs(r["mtime"] - mtime) > 1.0)
        if changed:
            self._invalidate_content(int(r["id"]))
        if changed or r["status"] != FileStatus.PRESENT.value:
            self.con.execute(
                "UPDATE media_files SET size=?, mtime=?, status=?, last_scan_job=?,"
                " full_path=? WHERE id=?",
                (size, mtime, FileStatus.PRESENT.value, job_id, full_path, r["id"]))
            return int(r["id"]), False, changed
        return int(r["id"]), False, False

    def _invalidate_content(self, file_id: int) -> None:
        """Drop everything derived from the old content of a changed file.

        No commit here: the caller owns the transaction.
        """
        for table in ("file_hashes", "perceptual_hashes", "lsh_bands",
                      "media_metadata"):
            self.con.execute(f"DELETE FROM {table} WHERE file_id=?",
                             (file_id,))
        self.con.execute(
            "UPDATE media_files SET width=0, height=0, duration_s=0,"
            " thumb_key='' WHERE id=?", (file_id,))
        GroupRepo(self.con).drop_member(file_id)

    def present_ids(self, source_id: int) -> list[int]:
        return [r[0] for r in self.con.execute(
            "SELECT id FROM media_files WHERE source_id=? AND status='present'",
            (source_id,))]

    def restore_present(self, file_ids: list[int]) -> None:
        with self.con:
            self.con.executemany(
                "UPDATE media_files SET status='present' WHERE id=?",
                [(i,) for i in file_ids])

    def upsert_batch(self, rows: list[tuple]) -> list[tuple[int, bool, bool]]:
        """rows: (source_id, rel_path, full_path, kind, size, mtime, job_id)."""
        out = []
        with self.con:
            for row in rows:
                out.append(self.upsert(*row))
        return out

    def set_av(self, file_id: int, width: int, height: int,
                duration_s: float = 0.0) -> None:
        self.con.execute(
            "UPDATE media_files SET width=?, height=?, duration_s=? WHERE id=?",
            (width, height, duration_s, file_id))

    def set_thumb_key(self, file_id: int, thumb_key: str) -> None:
        self.con.execute(
            "UPDATE media_files SET thumb_key=? WHERE id=?", (thumb_key, file_id))
        self.con.commit()

    # ---------------------------------------------------------------- Abfragen
    def get(self, file_id: int) -> MediaFile | None:
        r = self.con.execute(
            "SELECT * FROM media_files WHERE id=?", (file_id,)).fetchone()
        return _row_to_file(r) if r else None

    def iter_all(self, source_id: int | None = None,
                 kind: MediaKind | None = None,
                 only_present: bool = False) -> Iterator[MediaFile]:
        q = "SELECT * FROM media_files"
        cond, args = [], []
        if source_id is not None:
            cond.append("source_id=?"); args.append(source_id)
        if kind is not None:
            cond.append("kind=?"); args.append(kind.value)
        if only_present:
            cond.append("status='present'")
        if cond:
            q += " WHERE " + " AND ".join(cond)
        q += " ORDER BY id"
        for r in self.con.execute(q, args):
            yield _row_to_file(r)

    def list_paged(self, offset: int, limit: int,
                   source_id: int | None = None,
                   kind: MediaKind | None = None,
                   only_present: bool = False) -> tuple[list[MediaFile], int]:
        cond, args = [], []
        if source_id is not None:
            cond.append("source_id=?"); args.append(source_id)
        if kind is not None:
            cond.append("kind=?"); args.append(kind.value)
        if only_present:
            cond.append("status='present'")
        where = (" WHERE " + " AND ".join(cond)) if cond else ""
        total = self.con.execute(
            f"SELECT COUNT(*) FROM media_files{where}", args).fetchone()[0]
        rows = self.con.execute(
            f"SELECT * FROM media_files{where} ORDER BY id LIMIT ? OFFSET ?",
            [*args, limit, offset]).fetchall()
        return [_row_to_file(r) for r in rows], int(total)

    def count(self, source_id: int | None = None,
              kind: MediaKind | None = None) -> int:
        cond, args = [], []
        if source_id is not None:
            cond.append("source_id=?"); args.append(source_id)
        if kind is not None:
            cond.append("kind=?"); args.append(kind.value)
        where = (" WHERE " + " AND ".join(cond)) if cond else ""
        return int(self.con.execute(
            f"SELECT COUNT(*) FROM media_files{where}", args).fetchone()[0])

    def size_totals(self, source_id: int | None = None,
                    job_ids: set | None = None
                    ) -> dict[str, tuple[int, int]]:
        """{kind: (count, bytes)} — optional je Quelle (Review F-8)."""
        cond, args = [], []
        if source_id is not None:
            cond.append("source_id=?"); args.append(source_id)
        if job_ids is not None:
            clause, values = scan_clause(job_ids)
            cond.append(clause); args.extend(values)
        where = (" WHERE " + " AND ".join(cond)) if cond else ""
        out = {}
        for r in self.con.execute(
                "SELECT kind, COUNT(*) c, COALESCE(SUM(size),0) s"
                f" FROM media_files{where} GROUP BY kind", args):
            out[r["kind"]] = (r["c"], r["s"])
        return out

    def known_files(self, source_id: int) -> dict[str, tuple[int, int, float]]:
        """rel_path -> (id, size, mtime) of the recorded files of a source."""
        return {r[0]: (r[1], r[2], r[3]) for r in self.con.execute(
            "SELECT rel_path, id, size, mtime FROM media_files"
            " WHERE source_id=?", (source_id,))}

    def get_meta(self, file_id: int, key: str) -> str:
        r = self.con.execute(
            "SELECT value FROM media_metadata WHERE file_id=? AND key=?",
            (file_id, key)).fetchone()
        return r[0] if r else ""

    def set_meta(self, file_id: int, key: str, value: str) -> None:
        self.con.execute(
            "INSERT OR REPLACE INTO media_metadata (file_id, key, value)"
            " VALUES (?,?,?)", (file_id, key, value))
        self.con.commit()

    def mark_missing_pass(self, source_id: int, kind: str = "",
                          prefix: str = "") -> None:
        """Pass-1 eines Rescans: alles als missing markieren. Der Scan setzt
        gefundene Dateien per upsert zurück auf present."""
        q = ("UPDATE media_files SET status='missing' WHERE source_id=?"
             " AND status<>'removed'")
        args: list = [source_id]
        if kind:                      # a limited run only judges its scope
            q += " AND kind=?"
            args.append(kind)
        if prefix:
            q += " AND substr(rel_path, 1, ?)=?"
            args += [len(prefix), prefix]
        self.con.execute(q, args)
        self.con.commit()

    def missing_count(self, source_id: int | None = None,
                      active_only: bool = False) -> int:
        q = "SELECT COUNT(*) FROM media_files WHERE status='missing'"
        if active_only:
            q += f" AND {active_clause()}"
        args: list = []
        if source_id is not None:
            q += " AND source_id=?"; args.append(source_id)
        return int(self.con.execute(q, args).fetchone()[0])

    def delete_for_source(self, source_id: int) -> None:
        with self.con:
            self.con.execute("DELETE FROM media_files WHERE source_id=?", (source_id,))


class HashRepo:
    def __init__(self, con: sqlite3.Connection) -> None:
        self.con = con

    def get(self, file_id: int) -> sqlite3.Row | None:
        return self.con.execute(
            "SELECT * FROM file_hashes WHERE file_id=?", (file_id,)).fetchone()

    def set_partial(self, file_id: int, size: int, partial_sha256: str) -> None:
        self.con.execute(
            "INSERT INTO file_hashes (file_id, size, partial_sha256)"
            " VALUES (?,?,?) ON CONFLICT(file_id) DO UPDATE SET"
            " size=excluded.size, partial_sha256=excluded.partial_sha256",
            (file_id, size, partial_sha256))

    def set_full(self, file_id: int, size: int, sha256: str) -> None:
        self.con.execute(
            "INSERT INTO file_hashes (file_id, size, sha256)"
            " VALUES (?,?,?) ON CONFLICT(file_id) DO UPDATE SET"
            " size=excluded.size, sha256=excluded.sha256,"
            " computed_at=datetime('now')",
            (file_id, size, sha256))
        self.con.commit()

    def reset_full(self, file_id: int) -> None:
        """Nach Größen-/mtime-Änderung: Vollhash verwerfen."""
        self.con.execute(
            "UPDATE file_hashes SET sha256='' WHERE file_id=?", (file_id,))
        self.con.commit()

    def iter_by_sha256(self, sha256: str) -> list[int]:
        return [r[0] for r in self.con.execute(
            "SELECT file_id FROM file_hashes WHERE sha256=?", (sha256,))]

    def iter_unhashed(self, kind: MediaKind | None = None) -> Iterator[int]:
        q = ("SELECT m.id FROM media_files m LEFT JOIN file_hashes h"
             " ON m.id=h.file_id WHERE (h.sha256 IS NULL OR h.sha256='')"
             " AND m.status='present'")
        args: list = []
        if kind is not None:
            q += " AND m.kind=?"; args.append(kind.value)
        q += " ORDER BY m.id"
        for r in self.con.execute(q, args):
            yield r[0]

    def candidates_by_size(self, size: int) -> list[int]:
        """Stage-A-Vorfilter: gleiche Größe → nur diese paaren."""
        return [r[0] for r in self.con.execute(
            "SELECT file_id FROM file_hashes WHERE size=? AND sha256 != ''", (size,))]


class PhashRepo:
    def __init__(self, con: sqlite3.Connection) -> None:
        self.con = con

    def set(self, file_id: int, dhash: int, phash: int) -> None:
        self.con.execute(
            "INSERT INTO perceptual_hashes (file_id, dhash, phash) VALUES (?,?,?)"
            " ON CONFLICT(file_id) DO UPDATE SET dhash=excluded.dhash,"
            " phash=excluded.phash, computed_at=datetime('now')",
            (file_id, _u64_to_i64(dhash), _u64_to_i64(phash)))
        self.con.commit()

    def get(self, file_id: int) -> sqlite3.Row | None:
        return self.con.execute(
            "SELECT * FROM perceptual_hashes WHERE file_id=?", (file_id,)).fetchone()

    def iter_all(self) -> Iterator[tuple[int, int, int]]:
        for r in self.con.execute(
                "SELECT file_id, dhash, phash FROM perceptual_hashes ORDER BY file_id"):
            yield r[0], r[1], r[2]

    def unhashed_image_ids(self) -> list[int]:
        """Bilder ohne vollständigen LSH-Zustand (Review F-15).

        Phash und Bänder werden in zwei Transaktionen geschrieben — stürzt
        dazwischen etwas ab, hat das Bild einen Phash-Eintrag ABER fehlende
        Bänder und wäre nie wieder Kandidat. Self-Healing: auch
        "Phash da, Bänder fehlen" gilt als unbehandelt.
        """
        return [r[0] for r in self.con.execute(
            "SELECT m.id FROM media_files m"
            " LEFT JOIN perceptual_hashes p ON m.id=p.file_id"
            " LEFT JOIN lsh_bands b ON b.file_id=m.id"
            " WHERE m.kind='image' AND m.status='present'"
            " AND (p.file_id IS NULL OR b.file_id IS NULL)"
            " ORDER BY m.id")]


class LshRepo:
    """8 Bänder à 8 Bit über den 64-Bit-phash. Pigeonhole: Hamming ≤ 7 ⇒
    mindestens ein Band identisch."""

    NUM_BANDS = 8

    def __init__(self, con: sqlite3.Connection) -> None:
        self.con = con

    @staticmethod
    def bands_of(phash: int) -> list[int]:
        """8×8-Bit-Bänder (signed 0..65535), Reihenfolge band 0 = höchstes Byte."""
        u = phash & 0xFFFFFFFFFFFFFFFF
        return [(u >> (8 * (7 - i))) & 0xFF for i in range(8)]

    def replace_bands(self, file_id: int, phash: int) -> None:
        with self.con:
            self.con.execute("DELETE FROM lsh_bands WHERE file_id=?", (file_id,))
            self.con.executemany(
                "INSERT INTO lsh_bands (file_id, band_idx, band_value) VALUES (?,?,?)",
                [(file_id, i, v) for i, v in enumerate(self.bands_of(phash))])

    def find_candidates(self, phash: int, exclude_file_id: int | None = None
                        ) -> set[int]:
        """Vereinigung der Band-Buckets; exclude_file_id wird entfernt.

        Reiner Read — kein `with self.con` (Review F-9: BEGIN/COMMIT-
        Roundtrips pro Kandidatenabfrage).
        """
        out: set[int] = set()
        for i, v in enumerate(self.bands_of(phash)):
            for r in self.con.execute(
                    "SELECT file_id FROM lsh_bands WHERE band_idx=? AND band_value=?",
                    (i, v)):
                out.add(r[0])
        out.discard(exclude_file_id)
        return out

    def bucket_limit(self, phash: int, limit: int,
                     exclude_file_id: int | None = None) -> set[int] | None:
        """Wie find_candidates, aber None wenn ein Bucket > limit (→ Kategorie E)."""
        out: set[int] = set()
        for i, v in enumerate(self.bands_of(phash)):
            ids = [r[0] for r in self.con.execute(
                "SELECT file_id FROM lsh_bands WHERE band_idx=? AND band_value=?",
                (i, v))]
            if len(ids) > limit:
                return None
            out.update(ids)
        out.discard(exclude_file_id)
        return out

    def stats(self) -> list[tuple[int, int, int]]:
        """[(band_idx, distinct_values, max_bucket_size)]"""
        return [(r[0], r[1], r[2]) for r in self.con.execute(
            "SELECT band_idx, COUNT(DISTINCT band_value) dv,"
            " MAX(c) mx FROM (SELECT band_idx, band_value, COUNT(*) c"
            " FROM lsh_bands GROUP BY band_idx, band_value) GROUP BY band_idx"
            " ORDER BY band_idx")]


class GroupRepo:
    def __init__(self, con: sqlite3.Connection) -> None:
        self.con = con

    def create(self, category: DuplicateCategory, fingerprint: str,
               member_ids: list[int], original_file_id: int | None = None,
               original_role: str = "original") -> int:
        with self.con:
            cur = self.con.execute(
                "INSERT INTO duplicate_groups (category, fingerprint,"
                " original_file_id) VALUES (?,?,?)",
                (category.value, fingerprint, original_file_id))
            gid = int(cur.lastrowid)
            for fid in member_ids:
                role = original_role if fid == original_file_id else "member"
                self.con.execute(
                    "INSERT OR IGNORE INTO duplicate_members (group_id, file_id, role)"
                    " VALUES (?,?,?)", (gid, fid, role))
            self.con.commit()
        return gid

    def members(self, group_id: int,
                job_ids: set | None = None) -> list[MediaFile]:
        clause, args = scan_clause(job_ids, "m.")
        rows = self.con.execute(
            "SELECT m.* FROM media_files m JOIN duplicate_members d"
            " ON d.file_id=m.id WHERE d.group_id=? AND m.status<>'removed'"
            f" AND {clause} ORDER BY m.id", (group_id, *args)).fetchall()
        return [_row_to_file(r) for r in rows]

    def group_ids_for_file(self, file_id: int) -> list[int]:
        return [r[0] for r in self.con.execute(
            "SELECT group_id FROM duplicate_members WHERE file_id=?", (file_id,))]

    def get(self, group_id: int) -> sqlite3.Row | None:
        return self.con.execute(
            "SELECT * FROM duplicate_groups WHERE id=?", (group_id,)).fetchone()

    def replace_members(self, group_id: int, category: DuplicateCategory,
                        fingerprint: str, member_ids: set[int],
                        sources_by_id: dict) -> None:
        """New member set: keep the id, reset the decision (needs review)."""
        row = self.get(group_id)
        original = row["original_file_id"]
        if original not in member_ids:
            marks = ",".join("?" * len(member_ids))
            files = [_row_to_file(r) for r in self.con.execute(
                f"SELECT * FROM media_files WHERE id IN ({marks})",
                list(member_ids))]
            original = select_original(files, sources_by_id)
        with self.con:
            self.con.execute(
                "DELETE FROM duplicate_members WHERE group_id=?", (group_id,))
            self.con.executemany(
                "INSERT INTO duplicate_members (group_id, file_id, role)"
                " VALUES (?,?,?)",
                [(group_id, f, "original" if f == original else "member")
                 for f in sorted(member_ids)])
            self.con.execute(
                "UPDATE duplicate_groups SET category=?, fingerprint=?,"
                " original_file_id=?, decision=NULL, ai_rationale=''"
                " WHERE id=?",
                (category.value, fingerprint, original, group_id))

    def retire(self, group_id: int) -> None:
        """Remove an obsolete group; keep it if it has decision history."""
        history = self.con.execute(
            "SELECT 1 FROM user_decisions WHERE group_id=? LIMIT 1",
            (group_id,)).fetchone()
        if history:
            self.con.execute(
                "UPDATE duplicate_groups SET decision='superseded'"
                " WHERE id=?", (group_id,))
        else:
            self.con.execute(
                "DELETE FROM duplicate_groups WHERE id=?", (group_id,))
        self.con.commit()

    def ids_for_source(self, source_id: int) -> list[int]:
        return [r[0] for r in self.con.execute(
            "SELECT DISTINCT d.group_id FROM duplicate_members d JOIN"
            " media_files m ON m.id=d.file_id WHERE m.source_id=?",
            (source_id,))]

    def prune(self, group_ids: list[int]) -> None:
        """After files were forgotten: drop groups without a partner, give
        the others a new original if theirs is gone."""
        with self.con:
            for gid in group_ids:
                left = self.file_ids(gid)
                if len(left) < 2:
                    self.con.execute(
                        "DELETE FROM duplicate_groups WHERE id=?", (gid,))
                    continue
                if self.get(gid)["original_file_id"] in left:
                    continue
                original = min(left)
                self.con.execute(
                    "UPDATE duplicate_groups SET original_file_id=?,"
                    " decision=NULL WHERE id=?", (original, gid))
                self.con.execute(
                    "UPDATE duplicate_members SET role=CASE WHEN file_id=?"
                    " THEN 'original' ELSE 'member' END WHERE group_id=?",
                    (original, gid))

    def drop_member(self, file_id: int) -> None:
        """Take a changed file out of its groups (caller commits)."""
        for gid in self.group_ids_for_file(file_id):
            self.con.execute(
                "DELETE FROM duplicate_members WHERE group_id=? AND file_id=?",
                (gid, file_id))
            left = self.file_ids(gid)
            history = self.con.execute(
                "SELECT 1 FROM user_decisions WHERE group_id=? LIMIT 1",
                (gid,)).fetchone()
            if len(left) < 2:
                if history:
                    self.con.execute(
                        "UPDATE duplicate_groups SET decision='superseded'"
                        " WHERE id=?", (gid,))
                else:
                    self.con.execute(
                        "DELETE FROM duplicate_groups WHERE id=?", (gid,))
                continue
            row = self.get(gid)
            original = row["original_file_id"]
            if original not in left:
                original = min(left)
            self.con.execute(
                "UPDATE duplicate_groups SET original_file_id=?, decision=NULL"
                " WHERE id=?", (original, gid))
            self.con.execute(
                "UPDATE duplicate_members SET role=CASE WHEN file_id=? THEN"
                " 'original' ELSE 'member' END WHERE group_id=?",
                (original, gid))

    def set_original(self, group_id: int, file_id: int) -> None:
        with self.con:
            self.con.execute(
                "UPDATE duplicate_groups SET original_file_id=? WHERE id=?",
                (file_id, group_id))
            self.con.execute(
                "UPDATE duplicate_members SET role=CASE WHEN file_id=? THEN 'original'"
                " ELSE 'member' END WHERE group_id=?", (file_id, group_id))
            self.con.commit()

    def set_decision(self, group_id: int, decision: str | None) -> None:
        self.con.execute(
            "UPDATE duplicate_groups SET decision=? WHERE id=?", (decision, group_id))
        self.con.commit()

    def set_ai_rationale(self, group_id: int, text: str) -> None:
        self.con.execute(
            "UPDATE duplicate_groups SET ai_rationale=? WHERE id=?", (text, group_id))
        self.con.commit()

    def list_paged(self, offset: int, limit: int,
                   category: DuplicateCategory | None = None,
                   only_pending: bool = False,
                   kind: str = "",
                   job_ids: set | None = None
                   ) -> tuple[list[sqlite3.Row], int]:
        cond, args = [], []
        if job_ids is not None:
            # hide a group when fewer than two of its files would be shown
            clause, values = scan_clause(job_ids, "m.")
            members = ("(SELECT COUNT(*) FROM duplicate_members d JOIN"
                       " media_files m ON m.id=d.file_id WHERE"
                       " d.group_id=duplicate_groups.id AND"
                       " m.status<>'removed'")
            cond.append(f"{members} AND {clause}) >= MAX(1, MIN(2, {members})))")
            args.extend(values)
        # groups reduced to a single file by removing are done
        cond.append("NOT (EXISTS (SELECT 1 FROM duplicate_members d JOIN"
                    " media_files m ON m.id=d.file_id WHERE d.group_id="
                    "duplicate_groups.id AND m.status='removed') AND (SELECT"
                    " COUNT(*) FROM duplicate_members d JOIN media_files m ON"
                    " m.id=d.file_id WHERE d.group_id=duplicate_groups.id AND"
                    " m.status<>'removed') < 2)")
        # leftovers of removed sources (older versions) have no members
        cond.append("EXISTS (SELECT 1 FROM duplicate_members d WHERE"
                    " d.group_id=duplicate_groups.id)")
        if kind:                                    # 'image' or 'video'
            cond.append("EXISTS (SELECT 1 FROM duplicate_members d JOIN"
                        " media_files m ON m.id=d.file_id WHERE"
                        " d.group_id=duplicate_groups.id AND m.kind=?)")
            args.append(kind)
        if category is not None:
            cond.append("category=?"); args.append(category.value)
        if only_pending:    # no group decision, no file marked for removal
            cond.append("decision IS NULL")
            cond.append("NOT EXISTS (SELECT 1 FROM duplicate_members d JOIN"
                        " media_metadata x ON x.file_id=d.file_id AND"
                        " x.key='mark' AND x.value='remove'"
                        " WHERE d.group_id=duplicate_groups.id)")
        where = (" WHERE " + " AND ".join(cond)) if cond else ""
        total = int(self.con.execute(
            f"SELECT COUNT(*) FROM duplicate_groups{where}", args).fetchone()[0])
        rows = self.con.execute(
            f"SELECT * FROM duplicate_groups{where} ORDER BY id LIMIT ? OFFSET ?",
            [*args, limit, offset]).fetchall()
        return rows, total

    def count(self, category: DuplicateCategory | None = None) -> int:
        q = "SELECT COUNT(*) FROM duplicate_groups"
        args: list = []
        if category is not None:
            q += " WHERE category=?"; args.append(category.value)
        return int(self.con.execute(q, args).fetchone()[0])

    def counts_by_category(self, job_ids: set | None = None
                           ) -> dict[str, int]:
        if job_ids is not None:
            counts = {c.value: self.list_paged(0, 0, c, job_ids=job_ids)[1]
                      for c in DuplicateCategory}
            return {k: v for k, v in counts.items() if v}
        return {r["category"]: r["c"] for r in self.con.execute(
            "SELECT category, COUNT(*) c FROM duplicate_groups GROUP BY category")}

    def file_ids(self, group_id: int) -> list[int]:
        return [r[0] for r in self.con.execute(
            "SELECT file_id FROM duplicate_members WHERE group_id=?", (group_id,))]

    def delete(self, group_id: int) -> None:
        with self.con:
            self.con.execute("DELETE FROM duplicate_groups WHERE id=?", (group_id,))


class DecisionRepo:
    def __init__(self, con: sqlite3.Connection) -> None:
        self.con = con

    def record(self, group_id: int, file_id: int, kind: DecisionKind,
               original_file_id: int | None = None, note: str = "") -> int:
        cur = self.con.execute(
            "INSERT INTO user_decisions (group_id, file_id, kind,"
            " original_file_id, note) VALUES (?,?,?,?,?)",
            (group_id, file_id, kind.value, original_file_id, note))
        self.con.commit()
        return int(cur.lastrowid)

    def latest_for_group(self, group_id: int) -> list[sqlite3.Row]:
        return self.con.execute(
            "SELECT * FROM user_decisions WHERE group_id=?"
            " ORDER BY id", (group_id,)).fetchall()

    def for_file(self, file_id: int) -> list[sqlite3.Row]:
        return self.con.execute(
            "SELECT * FROM user_decisions WHERE file_id=? ORDER BY id",
            (file_id,)).fetchall()

    def list_paged(self, offset: int, limit: int,
                   job_ids: set | None = None
                   ) -> tuple[list[sqlite3.Row], int]:
        where, args = "", []
        if job_ids is not None:
            clause, args = scan_clause(job_ids)
            where = (" WHERE file_id IN (SELECT id FROM media_files"
                     f" WHERE {clause})")
        total = int(self.con.execute(
            f"SELECT COUNT(*) FROM user_decisions{where}", args).fetchone()[0])
        rows = self.con.execute(
            f"SELECT * FROM user_decisions{where} ORDER BY id DESC"
            " LIMIT ? OFFSET ?", [*args, limit, offset]).fetchall()
        return rows, total


class ScanJobRepo:
    def __init__(self, con: sqlite3.Connection) -> None:
        self.con = con
        # Set by a worker thread: cancel without a second DB writer.
        self.cancel_event = None
        # Set by a worker thread: live progress (phase, done, total).
        self.on_tick = None

    def tick(self, phase: str, done: int, total: int = 0) -> None:
        """Report live progress; total 0 means unknown."""
        if self.on_tick is not None:
            self.on_tick(phase, done, total)

    def create(self, source_id: int | None) -> int:
        # never reuse a number: files still point to deleted entries
        cur = self.con.execute(
            "INSERT INTO scan_jobs (id, source_id, status, phase) VALUES ("
            "1 + MAX(COALESCE((SELECT MAX(id) FROM scan_jobs), 0),"
            " COALESCE((SELECT MAX(last_scan_job) FROM media_files), 0),"
            " COALESCE((SELECT MAX(first_seen_job) FROM media_files), 0)),"
            " ?, 'pending', 'enumerate')", (source_id,))
        self.con.commit()
        return int(cur.lastrowid)

    def get(self, job_id: int) -> ScanJob | None:
        r = self.con.execute(
            "SELECT * FROM scan_jobs WHERE id=?", (job_id,)).fetchone()
        job = self._to_job(r) if r else None
        if job and self.cancel_event is not None and self.cancel_event.is_set():
            job.cancel_requested = True
        return job

    def list_recent(self, limit: int = 50) -> list[ScanJob]:
        return [self._to_job(r) for r in self.con.execute(
            "SELECT * FROM scan_jobs ORDER BY id DESC LIMIT ?", (limit,))]

    def unfinished(self) -> list[ScanJob]:
        return [self._to_job(r) for r in self.con.execute(
            "SELECT * FROM scan_jobs WHERE status IN ('pending','running','paused')"
            " ORDER BY id")]

    def set_status(self, job_id: int, status: ScanStatus,
                   phase: ScanPhase | None = None) -> None:
        if status in (ScanStatus.DONE, ScanStatus.FAILED, ScanStatus.CANCELLED):
            self.con.execute(
                "UPDATE scan_jobs SET status=?, phase=COALESCE(?,phase),"
                " finished_at=datetime('now') WHERE id=?",
                (status.value, phase.value if phase else None, job_id))
        else:
            self.con.execute(
                "UPDATE scan_jobs SET status=?, phase=COALESCE(?,phase),"
                " started_at=COALESCE(started_at, datetime('now')) WHERE id=?",
                (status.value, phase.value if phase else None, job_id))
        self.con.commit()

    def update_progress(self, job_id: int, found: int | None = None,
                        hashed: int | None = None,
                        errors: int | None = None) -> None:
        self.con.execute(
            "UPDATE scan_jobs SET files_found=COALESCE(?,files_found),"
            " files_hashed=COALESCE(?,files_hashed),"
            " files_error=COALESCE(?,files_error) WHERE id=?",
            (found, hashed, errors, job_id))
        self.con.commit()

    def delete(self, job_id: int, results: bool = False) -> int:
        """Remove the log entry; with results also what the database knows
        about the files of this scan. Files on disk are never touched."""
        removed = 0
        if results:
            groups = GroupRepo(self.con)
            chosen = "SELECT id FROM media_files WHERE last_scan_job=?"
            affected = [r[0] for r in self.con.execute(
                "SELECT DISTINCT group_id FROM duplicate_members"
                f" WHERE file_id IN ({chosen})", (job_id,))]
            with self.con:
                self.con.execute(
                    f"DELETE FROM scan_errors WHERE file_id IN ({chosen})", (job_id,))
                removed = self.con.execute(
                    "DELETE FROM media_files WHERE last_scan_job=?",
                    (job_id,)).rowcount
            groups.prune(affected)
            with self.con:
                self.con.execute(
                    "UPDATE sources SET (file_count, byte_count) = (SELECT COUNT(*),"
                    " COALESCE(SUM(size),0) FROM media_files m WHERE"
                    " m.source_id=sources.id AND m.status='present')")
        with self.con:
            self.con.execute("DELETE FROM scan_jobs WHERE id=?", (job_id,))
        return removed

    def set_cursor(self, job_id: int, cursor_path: str) -> None:
        self.con.execute(
            "UPDATE scan_jobs SET cursor_path=? WHERE id=?", (cursor_path, job_id))
        self.con.commit()

    def clear_cursor(self, job_id: int) -> None:
        """Cursor zurücksetzen (Resume-Start bei der Wurzel)."""
        self.con.execute(
            "UPDATE scan_jobs SET cursor_path='' WHERE id=?", (job_id,))
        self.con.commit()

    def clear_cancel(self, job_id: int) -> None:
        """Cancel-Flag löschen — nach einem Cancel-Abbruch (Resume)."""
        self.con.execute(
            "UPDATE scan_jobs SET cancel_requested=0 WHERE id=?", (job_id,))
        self.con.commit()

    def request_cancel(self, job_id: int) -> None:
        self.con.execute(
            "UPDATE scan_jobs SET cancel_requested=1 WHERE id=?", (job_id,))
        self.con.commit()

    def _to_job(self, r: sqlite3.Row) -> ScanJob:
        return ScanJob(id=r["id"], source_id=r["source_id"],
                       status=ScanStatus(r["status"]),
                       phase=ScanPhase(r["phase"]),
                       cursor_path=r["cursor_path"],
                       files_found=r["files_found"], files_hashed=r["files_hashed"],
                       files_error=r["files_error"],
                       cancel_requested=bool(r["cancel_requested"]),
                       started_at=r["started_at"] or "", finished_at=r["finished_at"] or "")


class SettingsRepo:
    def __init__(self, con: sqlite3.Connection) -> None:
        self.con = con

    def get(self, key: str, default: str = "") -> str:
        r = self.con.execute(
            "SELECT value FROM application_settings WHERE key=?", (key,)).fetchone()
        return r["value"] if r else default

    def set(self, key: str, value: str) -> None:
        self.con.execute(
            "INSERT INTO application_settings (key, value) VALUES (?,?)"
            " ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
        self.con.commit()

    def delete(self, key: str) -> None:
        self.con.execute("DELETE FROM application_settings WHERE key=?", (key,))
        self.con.commit()

    def all(self) -> dict[str, str]:
        return {r["key"]: r["value"] for r in
                self.con.execute("SELECT * FROM application_settings ORDER BY key")}


class ErrorRepo:
    def __init__(self, con: sqlite3.Connection) -> None:
        self.con = con

    def add(self, file_id: int | None, path: str, stage: str,
            message: str, code: str = "") -> int:
        cur = self.con.execute(
            "INSERT INTO scan_errors (file_id, path, stage, message, code)"
            " VALUES (?,?,?,?,?)", (file_id, path, stage, message, code))
        self.con.commit()
        return int(cur.lastrowid)

    def list_paged(self, offset: int, limit: int,
                   stage: str | None = None) -> tuple[list[sqlite3.Row], int]:
        cond, args = [], []
        if stage:
            cond.append("stage=?"); args.append(stage)
        where = (" WHERE " + " AND ".join(cond)) if cond else ""
        total = int(self.con.execute(
            f"SELECT COUNT(*) FROM scan_errors{where}", args).fetchone()[0])
        rows = self.con.execute(
            f"SELECT * FROM scan_errors{where} ORDER BY id DESC LIMIT ? OFFSET ?",
            [*args, limit, offset]).fetchall()
        return rows, total

    def count_by_stage(self) -> dict[str, int]:
        return {r["stage"]: r["c"] for r in self.con.execute(
            "SELECT stage, COUNT(*) c FROM scan_errors GROUP BY stage")}


class Repositories:
    """Bündel für Bequemlichkeit (main.py, Worker)."""

    def __init__(self, con: sqlite3.Connection) -> None:
        self.sources = SourceRepo(con)
        self.media = MediaRepo(con)
        self.hashes = HashRepo(con)
        self.phash = PhashRepo(con)
        self.lsh = LshRepo(con)
        self.groups = GroupRepo(con)
        self.decisions = DecisionRepo(con)
        self.jobs = ScanJobRepo(con)
        self.settings = SettingsRepo(con)
        self.errors = ErrorRepo(con)
        self.con = con