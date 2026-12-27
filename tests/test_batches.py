"""Scans in batches: limit, kind and folder."""
import os

from app.duplicates.pipeline import run_pipeline
from app.scanner.options import ScanOptions
from app.scanner.walker import attach_source


def _tree(root):
    for rel in ("a/1.jpg", "a/2.jpg", "a/3.jpg", "b/4.jpg", "b/5.mp4"):
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(rel.encode())


def _run(ctx, source, **kw):
    job = ctx.repos.jobs.create(source.id)
    return run_pipeline(ctx.repos, ctx.config, job, ScanOptions(**kw))


def _names(ctx, status="present"):
    return sorted(m.rel_path for m in ctx.repos.media.iter_all()
                  if m.status.value == status)


def test_limit_continues_and_scope_keeps_others(tmp_path):
    from app.core.paths import ApplicationPaths
    from app.gui.app_context import AppContext
    root = str(tmp_path / "fotos")
    _tree(root)
    ctx = AppContext(ApplicationPaths(base=str(tmp_path / "app")))
    source = attach_source(ctx.repos, "t", root)

    assert _run(ctx, source, limit=2)["remaining"] == 3
    assert len(_names(ctx)) == 2
    assert _run(ctx, source, limit=2)["remaining"] == 1
    assert _run(ctx, source, limit=2)["remaining"] == 0
    assert len(_names(ctx)) == 5

    os.remove(os.path.join(root, "a/1.jpg"))
    os.remove(os.path.join(root, "b/4.jpg"))
    _run(ctx, source, kind="video")
    assert _names(ctx, "missing") == []
    _run(ctx, source, folder=os.path.join(root, "a"))
    assert _names(ctx, "missing") == ["a/1.jpg"]


def test_second_folder_keeps_first_source(tmp_path, qapp):
    from app.core.paths import ApplicationPaths
    from app.gui.app_context import AppContext
    from app.gui.pages.scans_page import ScansPage
    (tmp_path / "one").mkdir()
    (tmp_path / "two").mkdir()
    ctx = AppContext(ApplicationPaths(base=str(tmp_path / "app")))
    page = ScansPage(ctx)
    first = page._source_for(str(tmp_path / "one"))
    second = page._source_for(str(tmp_path / "two"))
    assert first != second
    assert ctx.repos.sources.get(first).root_path.endswith("one")
