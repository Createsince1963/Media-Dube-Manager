# -*- coding: utf-8 -*-
"""Stage A: partial_sha256 + full_sha256 gegen hashlib-Referenz;
Stage-A-Gruppe entsteht."""
from __future__ import annotations

import hashlib
import os

import pytest

from app.duplicates.sha256 import full_sha256, hash_file, partial_sha256, stage_a
from app.scanner.walker import attach_source


@pytest.fixture()
def big_file(tmp_path):
    """9-MiB-Datei: > 2 Blöcke (partial = Kopf+Fuß, nicht ganzer Inhalt)."""
    p = tmp_path / "big.bin"
    blk = 4 * 1024 * 1024
    with open(p, "wb") as f:
        f.write(os.urandom(blk))
        f.write(os.urandom(blk))
        f.write(os.urandom(blk))
    return str(p)


class TestPartialSha256:
    def test_small_file_matches_full(self, tmp_path):
        p = tmp_path / "small.bin"
        data = os.urandom(1024)
        p.write_bytes(data)
        assert partial_sha256(str(p)) == hashlib.sha256(data).hexdigest()

    def test_big_file_head_tail(self, big_file):
        with open(big_file, "rb") as f:
            head = f.read(4 * 1024 * 1024)
            size = os.path.getsize(big_file)
            f.seek(size - 4 * 1024 * 1024)
            tail = f.read(4 * 1024 * 1024)
        expect = hashlib.sha256(head + tail).hexdigest()
        assert partial_sha256(big_file) == expect

    def test_exactly_two_blocks(self, tmp_path):
        p = tmp_path / "two.bin"
        data = os.urandom(2 * 4 * 1024 * 1024)
        p.write_bytes(data)
        assert partial_sha256(str(p)) == hashlib.sha256(data).hexdigest()

    def test_deterministic(self, tmp_path):
        p = tmp_path / "det.bin"
        p.write_bytes(os.urandom(3 * 1024 * 1024))
        assert partial_sha256(str(p)) == partial_sha256(str(p))


class TestFullSha256:
    def test_matches_hashlib(self, tmp_path):
        data = os.urandom(5 * 1024 * 1024 + 123)
        p = tmp_path / "full.bin"
        p.write_bytes(data)
        assert full_sha256(str(p)) == hashlib.sha256(data).hexdigest()

    def test_empty_file(self, tmp_path):
        p = tmp_path / "empty.bin"
        p.write_bytes(b"")
        assert full_sha256(str(p)) == hashlib.sha256(b"").hexdigest()

    def test_deterministic(self, tmp_path):
        p = tmp_path / "d.bin"
        p.write_bytes(os.urandom(1000))
        assert full_sha256(str(p)) == full_sha256(str(p))


class TestHashFile:
    def test_persists(self, repos, tmp_path, config):
        p = tmp_path / "x.bin"
        p.write_bytes(os.urandom(2048))
        from app.core.models import MediaKind
        src = attach_source(repos, "S", str(tmp_path))
        fid, is_new, _ = repos.media.upsert(
            src.id, "x.bin", str(p), MediaKind.IMAGE, 2048, 0.0)
        part, full = hash_file(fid, str(p), 2048, repos, config)
        assert part == full == hashlib.sha256(p.read_bytes()).hexdigest()
        row = repos.hashes.get(fid)
        assert row["sha256"] == full

    def test_missing_file_error_no_abort(self, repos, tmp_path, config):
        from app.core.models import MediaKind
        src = attach_source(repos, "S", str(tmp_path))
        fid, _, _ = repos.media.upsert(
            src.id, "ghost.png", str(tmp_path / "ghost.png"),
            MediaKind.IMAGE, 10, 0.0)
        part, full = hash_file(fid, str(tmp_path / "ghost.png"), 10,
                               repos, config)
        assert (part, full) == ("", "")
        errs, total = repos.errors.list_paged(0, 10, stage="sha256")
        assert total == 1


class TestStageA:
    def test_group_created(self, repos, config, tmp_path):
        from app.core.models import MediaKind
        src = attach_source(repos, "S", str(tmp_path))
        blob = os.urandom(5000)
        for i, name in enumerate(("o.png", "c1.png", "c2.png")):
            p = tmp_path / name
            p.write_bytes(blob)
            repos.media.upsert(src.id, name, str(p), MediaKind.IMAGE,
                               len(blob), 1000.0)
        # Einzelstück gleiche Größe, anderer Inhalt
        other = tmp_path / "lonely.png"
        other.write_bytes(os.urandom(5000))
        repos.media.upsert(src.id, "lonely.png", str(other), MediaKind.IMAGE,
                           5000, 1000.0)

        created = stage_a(repos, config)
        assert len(created) == 1
        g = repos.groups.get(created[0])
        assert g["category"] == "A"
        assert g["fingerprint"] == hashlib.sha256(blob).hexdigest()
        assert len(repos.groups.file_ids(created[0])) == 3

    def test_hash_cache_skipped(self, repos, config, tmp_path):
        from app.core.models import MediaKind
        src = attach_source(repos, "S", str(tmp_path))
        blob = os.urandom(3000)
        ids = []
        for name in ("o.png", "c.png"):
            p = tmp_path / name
            p.write_bytes(blob)
            fid, _, _ = repos.media.upsert(src.id, name, str(p),
                                           MediaKind.IMAGE, len(blob), 1000.0)
            ids.append(fid)
        stage_a(repos, config)
        # zweiter Lauf: nichts neu zu hashen, keine Doppel-Gruppe
        created = stage_a(repos, config)
        assert created == []

    def test_idempotent_groups(self, repos, config, tmp_path):
        from app.core.models import MediaKind
        src = attach_source(repos, "S", str(tmp_path))
        blob = os.urandom(2000)
        for name in ("o.png", "c.png"):
            p = tmp_path / name
            p.write_bytes(blob)
            repos.media.upsert(src.id, name, str(p), MediaKind.IMAGE,
                               len(blob), 1000.0)
        first = stage_a(repos, config)
        # Hashes löschen → erneutes Pairing darf keine zweite Gruppe anlegen
        repos.con.execute("DELETE FROM duplicate_members")
        repos.con.execute("DELETE FROM duplicate_groups")
        repos.con.commit()
        second = stage_a(repos, config)
        assert len(second) == len(first)

class TestPrefilter:
    def test_full_hash_only_on_size_and_partial_collision(
            self, repos, tmp_path, config):
        from app.core.models import MediaKind
        src = attach_source(repos, "S", str(tmp_path))
        blk = 1024 * 1024
        config.values["hash_block_mib"] = 1
        base = os.urandom(3 * blk)
        files = {
            "same_a.mp4": base,
            "same_b.mp4": base,
            "middle.mp4": base[:blk + 10] + b"x" + base[blk + 11:],
            "head.mp4": b"y" + base[1:],
            "lonely.mp4": os.urandom(100),
        }
        ids = {}
        for name, data in files.items():
            p = tmp_path / name
            p.write_bytes(data)
            ids[name] = repos.media.upsert(
                src.id, name, str(p), MediaKind.VIDEO, len(data), 1.0)[0]
        created = stage_a(repos, config)

        def row(name):
            return repos.hashes.get(ids[name])

        assert row("lonely.mp4") is None
        assert row("head.mp4")["sha256"] == ""
        assert row("middle.mp4")["sha256"] != row("same_a.mp4")["sha256"] != ""
        assert len(created) == 1
        assert sorted(repos.groups.file_ids(created[0])) == sorted(
            [ids["same_a.mp4"], ids["same_b.mp4"]])
