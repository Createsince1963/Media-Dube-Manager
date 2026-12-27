# -*- coding: utf-8 -*-
"""Sorting into a target folder: naming, selection, move/copy and undo."""
from __future__ import annotations

import os
from datetime import datetime

from app.core.paths import ApplicationPaths
from app.duplicates.pipeline import run_pipeline
from app.gui.app_context import AppContext
from app.organize import mover, naming, planner

WHEN = datetime(2025, 10, 27, 14, 41, 10)


def _library(tmp_path):
    lib = tmp_path / "lib"
    (lib / "sub").mkdir(parents=True)
    for rel, data in (("a.jpg", b"same"), ("sub/b.jpg", b"same"),
                      ("c.jpg", b"other")):
        (lib / rel).write_bytes(data * 100)
        os.utime(lib / rel, (WHEN.timestamp(), WHEN.timestamp()))
    ctx = AppContext(ApplicationPaths(base=str(tmp_path / "proj")))
    ctx.repos.sources.add("lib", str(lib))
    run_pipeline(ctx.repos, ctx.config, ctx.repos.jobs.create(None))
    return ctx, lib


def test_template_matches_requested_layout():
    assert naming.folder_parts("[Y]\\[M].[Y]", WHEN, "x") == ["2025", "10.2025"]
    assert naming.file_name("[[Y]][D].[M].([h].[m].[s])", WHEN, "x", ".jpg") \
        == "[2025]27.10.(14.41.10).jpg"
    assert naming.folder_parts("..\\a:b", WHEN, "x") == ["_", "a_b"]


def test_move_keeps_one_copy_never_overwrites_and_undoes(tmp_path):
    ctx, lib = _library(tmp_path)
    target = tmp_path / "out"
    files = planner.select_files(ctx.repos, planner.SCOPE_UNIQUE)
    assert len(files) == 2
    ops, _ = planner.plan(files, str(target), "[Y]", "[Y]", "modified")
    assert sorted(os.path.basename(o.target) for o in ops) \
        == ["2025.jpg", "2025_2.jpg"]
    done, errors, journal = mover.execute(ctx.repos, ctx.paths, ops, str(target))
    assert (done, errors) == (2, [])
    assert sorted(os.listdir(target / "2025")) == ["2025.jpg", "2025_2.jpg"]
    assert all(os.path.isfile(m.full_path) for m in ctx.repos.media.iter_all())
    assert mover.undo(ctx.repos, ctx.paths, journal) == (2, [])
    assert (lib / "c.jpg").exists() and not os.listdir(target / "2025")


def test_copy_leaves_sources_and_refuses_existing_target(tmp_path):
    ctx, lib = _library(tmp_path)
    target = tmp_path / "out"
    files = planner.select_files(ctx.repos, planner.SCOPE_DUPLICATES)
    ops, _ = planner.plan(files, str(target), "", "[name]", "modified")
    assert mover.execute(ctx.repos, ctx.paths, ops, str(target), "copy")[0] == 1
    done, errors, journal = mover.execute(ctx.repos, ctx.paths, ops,
                                          str(target), "copy")
    assert done == 0 and errors
    assert (lib / "a.jpg").exists() and (lib / "sub" / "b.jpg").exists()


def test_marked_files_move_out_and_come_back(tmp_path):
    from app.organize import marks
    ctx, lib = _library(tmp_path)
    marks.mark_all_copies(ctx.repos, planner.redundant_ids(ctx.repos))
    assert len(marks.marked_ids(ctx.repos)) == 1
    assert marks.groups_losing_all(ctx.repos) == 0
    ops = marks.plan_removal(ctx.repos, str(tmp_path / "trash"))
    done, errors, journal = mover.execute(
        ctx.repos, ctx.paths, ops, str(tmp_path / "trash"), mover.REMOVE)
    assert (done, errors) == (1, [])
    assert ctx.repos.groups.list_paged(0, 10)[1] == 0
    run_pipeline(ctx.repos, ctx.config, ctx.repos.jobs.create(None))
    assert ctx.repos.media.missing_count() == 0
    assert mover.undo(ctx.repos, ctx.paths, journal) == (1, [])
    assert ctx.repos.groups.list_paged(0, 10)[1] == 1


def test_keep_source_structure(tmp_path):
    from app.core.models import MediaFile, MediaKind, FileStatus
    path = tmp_path / "src" / "Urlaub Italien" / "Tag 1" / "a.jpg"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"x")

    def media(file_id, source_id):
        return MediaFile(
            id=file_id, source_id=source_id,
            rel_path="Urlaub Italien/Tag 1/a.jpg", full_path=str(path),
            kind=MediaKind.IMAGE, size=1, mtime=0, width=0, height=0,
            duration_s=0, status=FileStatus.PRESENT, first_seen_job=None,
            last_scan_job=None, thumb_key="")

    target = str(tmp_path / "out")
    ops, _ = planner.plan([media(1, 1)], target, naming.KEEP_STRUCTURE, "[name]")
    assert os.path.relpath(ops[0].target, target) == os.path.join(
        "Urlaub Italien", "Tag 1", "a.jpg")

    ops, _ = planner.plan([media(1, 1), media(2, 2)], target,
                          naming.KEEP_STRUCTURE, "[name]",
                          source_labels={1: "NAS", 2: "USB"})
    assert sorted(os.path.relpath(o.target, target).split(os.sep)[0]
                  for o in ops) == ["NAS", "USB"]


def test_copy_reports_file_progress(tmp_path):
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"x" * (mover.CHUNK + 10))
    seen = []
    mover._transfer(str(source), str(tmp_path / "out" / "clip.mp4"), mover.COPY,
                    lambda _path, phase, done, total: seen.append((phase, done, total)))
    size = 3 * (mover.CHUNK + 10)
    assert seen[-1] == ("verify_source", size, size)
    assert (tmp_path / "out" / "clip.mp4").read_bytes() == source.read_bytes()
