"""Folder prefix, scan deletion and language fallback."""
from __future__ import annotations

import os

from app.core import i18n
from app.core.models import MediaKind, ScanStatus
from app.organize import tag_folder


def _file(repos, paths, root, name="a.jpg"):
    os.makedirs(root, exist_ok=True)
    full = os.path.join(root, name)
    with open(full, "wb") as handle:
        handle.write(b"x")
    source = repos.sources.add("s", root)
    job = repos.jobs.create(source)
    repos.media.upsert(source, name, full, MediaKind.IMAGE, 1, 1.0, job_id=job)
    return source, job, full


def test_tag_and_untag(repos, paths, tmp_path):
    root = str(tmp_path / "Photos")
    source, _job, full = _file(repos, paths, root)
    new = tag_folder.rename(repos, paths, source)
    assert os.path.basename(new) == "DubScan_Photos" and os.path.isdir(new)
    assert repos.sources.get(source).root_path == new
    assert tag_folder.current_path(paths, full) == os.path.join(new, "a.jpg")
    assert tag_folder.rename(repos, paths, source, tag=False) == root
    assert os.path.isfile(full)


def test_drive_root_is_blocked():
    assert tag_folder.blocked(os.path.abspath(os.sep))


def test_delete_scan(repos, paths, tmp_path):
    _source, job, full = _file(repos, paths, str(tmp_path / "p"))
    repos.jobs.set_status(job, ScanStatus.RUNNING)
    assert repos.jobs.get(job).started_at
    repos.jobs.delete(job)
    assert repos.jobs.create(None) > job        # number not reused
    assert repos.jobs.delete(job, results=True) == 1
    assert os.path.isfile(full)


def test_language():
    i18n.set_language("en")
    assert i18n.tr("Speichern") == "Save"
    i18n.set_language("de")
    assert i18n.tr("Speichern") == "Speichern"
