"""Resetting scan results and the action history."""
import os
import shutil

from app.core.paths import ApplicationPaths
from app.database.connection import backup_database
from app.duplicates.pipeline import run_pipeline
from app.gui.app_context import AppContext
from app.organize import mover, planner


def _setup(tmp_path):
    ctx = AppContext(ApplicationPaths(base=str(tmp_path / "app")))
    sources = []
    for name in ("one", "two"):
        root = tmp_path / name
        root.mkdir()
        (root / "a.jpg").write_bytes(b"same")
        sources.append(ctx.repos.sources.get(
            ctx.repos.sources.add(name, str(root))))
    shutil.copy(tmp_path / "one" / "a.jpg", tmp_path / "one" / "b.jpg")
    run_pipeline(ctx.repos, ctx.config, ctx.repos.jobs.create(None))
    return ctx, sources


def test_reset_one_source_then_all(tmp_path):
    ctx, (one, two) = _setup(tmp_path)
    backup = backup_database(ctx.con, str(tmp_path / "bak"))
    assert os.path.getsize(backup) > 0
    assert ctx.repos.sources.reset_results(two.id) == 1
    assert ctx.repos.groups.list_paged(0, 10)[1] == 1      # pair in "one" stays
    ctx.repos.sources.delete(one.id)
    assert ctx.con.execute(
        "SELECT COUNT(*) FROM duplicate_groups").fetchone()[0] == 0
    assert ctx.repos.sources.reset_results() == 0
    assert (tmp_path / "one" / "a.jpg").exists()


def test_history_lists_runs_and_undo_restores_files(tmp_path):
    ctx, (one, _two) = _setup(tmp_path)
    files = list(ctx.repos.media.iter_all(source_id=one.id))
    target = str(tmp_path / "out")
    ops, _ = planner.plan(files, target, "", "[name]")
    mover.execute(ctx.repos, ctx.paths, ops, target, mover.MOVE)
    run = mover.history(ctx.paths)[0]
    assert (run["mode"], run["count"], run["undone"]) == (mover.MOVE, 2, False)
    ctx.repos.sources.reset_results()        # undo still works afterwards
    done, errors = mover.undo(ctx.repos, ctx.paths, run["path"])
    assert (done, errors) == (2, [])
    assert sorted(os.listdir(tmp_path / "one")) == ["a.jpg", "b.jpg"]
    assert mover.history(ctx.paths)[0]["undone"]
    assert mover.last_journal(ctx.paths) is None
