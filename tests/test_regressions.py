# -*- coding: utf-8 -*-
"""Regression tests for duplicate-detection bugs and scan cancelling."""
from __future__ import annotations

import os
import shutil
import subprocess
import threading

import numpy as np
import pytest
from PIL import Image

from app.core.config import _find_ffmpeg
from app.core.models import ScanStatus
from app.database.connection import connect
from app.database.repositories import Repositories
from app.duplicates.pipeline import run_pipeline
from app.duplicates.video_fp import frame_hashes
from app.scanner import walker
from app.scanner.walker import attach_source


@pytest.fixture()
def source(repos, tmp_path, monkeypatch):
    monkeypatch.setattr(walker, "volume_info", lambda path: None)
    root = tmp_path / "src"
    root.mkdir()
    return attach_source(repos, "S", str(root))


def _scan(repos, config, source):
    return run_pipeline(repos, config, repos.jobs.create(source.id))


def _image(seed: int) -> Image.Image:
    pixels = np.random.RandomState(seed).randint(0, 255, (8, 8), np.uint8)
    return Image.fromarray(pixels).resize((256, 256), 0).convert("RGB")


def _groups(repos):
    """[(category, {file names})] of all active groups."""
    out = []
    for row in repos.groups.list_paged(0, 1000)[0]:
        if row["decision"] == "superseded":
            continue
        names = {m.rel_path for m in repos.groups.members(row["id"])}
        out.append((row["category"], names))
    return out


def _video(path: str, filters: str) -> None:
    subprocess.run(
        [shutil.which("ffmpeg") or os.path.join(_find_ffmpeg(), "ffmpeg.exe"),
         "-v", "error", "-y",
         "-f", "lavfi", "-i", "testsrc=size=320x180:rate=25:duration=2",
         "-f", "lavfi", "-i", filters + "=size=320x180:rate=25",
         "-filter_complex",
         "[1:v]trim=duration=18,setpts=PTS-STARTPTS[t];"
         "[0:v][t]concat=n=2:v=1[v]",
         "-map", "[v]", "-pix_fmt", "yuv420p", path],
        check=True, timeout=120)


@pytest.fixture()
def video_config(config):
    if not config.ffmpeg_ok and not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg not available")
    return config


def test_videos_with_same_intro_are_not_duplicates(repos, video_config, source):
    _video(os.path.join(source.root_path, "a.mp4"), "testsrc2")
    _video(os.path.join(source.root_path, "b.mp4"), "smptebars")
    run_pipeline(repos, video_config, repos.jobs.create(source.id))
    assert "D" not in repos.groups.counts_by_category()


def test_frame_samples_cover_the_whole_video(video_config, tmp_path):
    a, b = str(tmp_path / "a.mp4"), str(tmp_path / "b.mp4")
    _video(a, "testsrc2")
    _video(b, "smptebars")
    ha = frame_hashes(a, video_config.ffmpeg_exe, 12, 20.0)
    hb = frame_hashes(b, video_config.ffmpeg_exe, 12, 20.0)
    assert len(ha) == len(hb) == 12
    assert sum(x != y for x, y in zip(ha, hb)) >= 8


def test_changed_file_is_no_longer_an_exact_duplicate(repos, config, source):
    a = os.path.join(source.root_path, "a.png")
    b = os.path.join(source.root_path, "b.png")
    _image(1).save(a)
    shutil.copy(a, b)
    _scan(repos, config, source)
    _image(2).save(b)
    os.utime(b, (2_000_000_000, 2_000_000_000))
    _scan(repos, config, source)
    assert _groups(repos) == []


def test_later_copy_joins_the_exact_group(repos, config, source):
    a = os.path.join(source.root_path, "a.png")
    _image(1).save(a)
    shutil.copy(a, os.path.join(source.root_path, "b.png"))
    _scan(repos, config, source)
    shutil.copy(a, os.path.join(source.root_path, "c.png"))
    _scan(repos, config, source)
    assert _groups(repos) == [("A", {"a.png", "b.png", "c.png"})]


def test_similar_images_form_one_group(repos, config, source):
    for i in range(20):
        img = _image(3)
        img.putpixel((0, 0), (i, i, i))
        img.save(os.path.join(source.root_path, f"{i:02d}.png"))
    _scan(repos, config, source)
    groups = _groups(repos)
    assert len(groups) == 1
    assert len(groups[0][1]) == 20


def test_rescan_keeps_one_video_group_and_the_decision(repos, video_config,
                                                       source):
    a = os.path.join(source.root_path, "a.mp4")
    _video(a, "testsrc2")
    shutil.copy(a, os.path.join(source.root_path, "b.mp4"))
    _scan(repos, video_config, source)
    gid = [r["id"] for r in repos.groups.list_paged(0, 10)[0]
           if r["category"] == "D"][0]
    repos.groups.set_decision(gid, "ignore")
    _scan(repos, video_config, source)
    rows = [r for r in repos.groups.list_paged(0, 10)[0] if r["category"] == "D"]
    assert [(r["id"], r["decision"]) for r in rows] == [(gid, "ignore")]


def test_cancel_reaches_a_running_scan(paths, config, monkeypatch):
    from app.duplicates import pipeline
    from app.workers.scan_worker import ScanWorker

    # the worker opens paths.db_path, so the job has to live there
    con = connect(paths.db_path)
    job_id = Repositories(con).jobs.create(None)
    started = threading.Event()
    seen = []

    def fake_pipeline(repos_, config_, job_):
        started.set()
        for _ in range(100):
            if repos_.jobs.get(job_).cancel_requested:
                seen.append(True)
                break
            threading.Event().wait(0.02)
        return {"cancelled": bool(seen)}

    monkeypatch.setattr(pipeline, "run_pipeline", fake_pipeline)
    worker = ScanWorker(paths.db_path, config, job_id)
    worker.start()
    assert started.wait(5)
    worker.cancel()
    assert worker.wait(10000)
    con.close()
    assert seen


def test_cancelled_enumeration_does_not_mark_files_missing(repos, config,
                                                           source,
                                                           monkeypatch):
    for i in range(120):
        _image(i).resize((16, 16)).save(
            os.path.join(source.root_path, f"{i:03d}.png"))
    _scan(repos, config, source)
    job_id = repos.jobs.create(source.id)
    mark_missing = repos.media.mark_missing_pass

    def mark_missing_then_cancel(source_id):
        mark_missing(source_id)
        repos.jobs.request_cancel(job_id)   # user clicks cancel mid-walk

    monkeypatch.setattr(repos.media, "mark_missing_pass",
                        mark_missing_then_cancel)
    run_pipeline(repos, config, job_id)
    assert repos.jobs.get(job_id).status == ScanStatus.CANCELLED
    assert repos.media.missing_count(source.id) == 0
