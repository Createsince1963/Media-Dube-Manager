# -*- coding: utf-8 -*-
"""Video-Fingerprints (Stufe D): ffprobe-Metadaten, Frame-Hashes,
resolution_class, bucket_key, stage_d mit echten ffmpeg-Videos."""
from __future__ import annotations

import os
import subprocess

import pytest

from app.duplicates.video_fp import (VideoFingerprint, bucket_key,
                                     ffprobe_json, frame_hashes,
                                     resolution_class, stage_d)
from app.scanner.walker import attach_source, walk_source

pytest.importorskip("numpy")


def _probe_or_skip(config) -> None:
    if not config.ffmpeg_ok:
        pytest.skip("ffmpeg/ffprobe nicht verfügbar")


class TestProbe:
    def test_ffprobe_json_fields(self, config, tmp_path):
        """ffprobe_json: duration/width/height/codec gesetzt."""
        _probe_or_skip(config)
        p = str(tmp_path / "v.mp4")
        subprocess.run([config.ffmpeg_exe, "-v", "error", "-y",
                        "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=10",
                        "-t", "1", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                        p], capture_output=True, timeout=120)
        info = ffprobe_json(p, config.ffprobe_exe)
        assert info["width"] == 160
        assert info["height"] == 120
        assert info["duration"] > 0.0
        assert info["codec"] == "h264"

    def test_ffprobe_json_missing_file(self, config):
        """Fehlende Datei → leeres dict (exit≠0), kein Raise."""
        _probe_or_skip(config)
        info = ffprobe_json("/nonexistent/nope.mp4", config.ffprobe_exe)
        assert info == {}

    def test_ffprobe_json_broken_file(self, config, tmp_path):
        """Müll-Datei → leeres dict (JSON kaputt / exit≠0)."""
        _probe_or_skip(config)
        junk = str(tmp_path / "junk.mp4")
        with open(junk, "wb") as f:
            f.write(b"garbage" * 40)
        info = ffprobe_json(junk, config.ffprobe_exe)
        assert info == {}


class TestClasses:
    def test_resolution_class(self):
        assert resolution_class(0) == 0
        assert resolution_class(16) == 1
        assert resolution_class(640) == 40
        assert resolution_class(1280) == 80
        assert resolution_class(1920) == 120

    def test_bucket_key_tolerance(self):
        k1 = bucket_key(1280, 10.0, 0.02)
        k2 = bucket_key(1280, 10.1, 0.02)      # ±0.1 > 0.02 → anderes Bucket
        k3 = bucket_key(1280, 10.01, 0.02)     # ±0.01 < 0.02 → gleiches
        assert k1[0] == k3[0]
        assert k1 != k2
        assert k1[0] == 80   # resolution_class-Komponente
        # Breite ändert Bucket
        assert bucket_key(640, 10.0, 0.02) != k1

    def test_fingerprint_hex_roundtrip(self):
        fp = VideoFingerprint(3.5, 1280, 720, "h264",
                              [1, 2, 3, 0xFFFFFFFFFFFFFFFF])
        text = fp.to_hex()
        back = VideoFingerprint.from_hex(text, duration=3.5, width=1280,
                                         height=720, codec="h264")
        assert back.duration == pytest.approx(3.5)
        assert back.width == 1280
        assert back.height == 720
        assert back.codec == "h264"
        assert back.hashes == [1, 2, 3, 0xFFFFFFFFFFFFFFFF]


class TestStageD:
    def test_frame_hashes_real_video(self, config, tmp_path):
        """frame_hashes liefert n Samples (nicht leer) für echtes Video."""
        _probe_or_skip(config)
        p = str(tmp_path / "v.mp4")
        subprocess.run([config.ffmpeg_exe, "-v", "error", "-y",
                        "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=10",
                        "-t", "1", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                        p], capture_output=True, timeout=120)
        hashes = frame_hashes(p, config.ffmpeg_exe, 6, 1.0)
        assert len(hashes) == 6
        assert all(isinstance(h, int) for h in hashes)

    def test_identical_videos_one_d_group(self, repos, config, tmp_path):
        """Zwei identische testsrc2-Videos → 1 D-Gruppe (2 Mitglieder)."""
        _probe_or_skip(config)
        root = str(tmp_path / "src")
        os.makedirs(root, exist_ok=True)
        base = "testsrc2=size=160x120:rate=10"
        for name in ("v1.mp4", "v2.mp4"):
            subprocess.run([config.ffmpeg_exe, "-v", "error", "-y",
                            "-f", "lavfi", "-i", base, "-t", "1",
                            "-c:v", "libx264", "-pix_fmt", "yuv420p",
                            os.path.join(root, name)],
                           capture_output=True, timeout=120)
        src = attach_source(repos, "S", root)
        job = repos.jobs.create(src.id)
        walk_source(src, job, repos, config)
        summary = stage_d(repos, config)
        assert summary["hashed"] == 2
        assert summary["groups_d"] == 1
        assert repos.groups.count() == 1
        rows, total = repos.groups.list_paged(0, 10)
        assert total == 1
        assert rows[0]["category"] == "D"
        assert len(repos.groups.file_ids(rows[0]["id"])) == 2

    def test_different_videos_no_group(self, repos, config, tmp_path):
        """Zwei verschiedene Videos (anders Auflösung) → keine D-Gruppe."""
        _probe_or_skip(config)
        root = str(tmp_path / "src")
        os.makedirs(root, exist_ok=True)
        subprocess.run([config.ffmpeg_exe, "-v", "error", "-y",
                        "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=10",
                        "-t", "1", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                        os.path.join(root, "a.mp4")],
                       capture_output=True, timeout=120)
        subprocess.run([config.ffmpeg_exe, "-v", "error", "-y",
                        "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=10",
                        "-t", "1", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                        os.path.join(root, "b.mp4")],
                       capture_output=True, timeout=120)
        src = attach_source(repos, "S", root)
        job = repos.jobs.create(src.id)
        walk_source(src, job, repos, config)
        summary = stage_d(repos, config)
        assert summary["hashed"] == 2
        assert summary["groups_d"] == 0
        assert repos.groups.count() == 0

    def test_stage_d_errors_on_garbage(self, repos, config, tmp_path):
        """Müll-MP4 → ErrorRepo(stage="video"), kein Abbruch."""
        _probe_or_skip(config)
        root = str(tmp_path / "src")
        os.makedirs(root, exist_ok=True)
        with open(os.path.join(root, "garbage.mp4"), "wb") as f:
            f.write(b"not a video" * 30)
        src = attach_source(repos, "S", root)
        job = repos.jobs.create(src.id)
        walk_source(src, job, repos, config)
        summary = stage_d(repos, config)
        assert summary.get("errors", 0) >= 1
        assert summary.get("hashed", 0) == 0
        errs = repos.errors.count_by_stage()
        assert errs.get("video", 0) >= 1