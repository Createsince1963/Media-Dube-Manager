"""Damaged files: marking, clearing and the undoable move."""
from __future__ import annotations

import os
from types import SimpleNamespace

from PIL import Image

from app.database.connection import connect
from app.database.repositories import Repositories
from app.organize import mover
from app.security import checks, defects


def test_mark_move_and_undo(tmp_path):
    source = tmp_path / "src"
    source.mkdir()
    bad = source / "bad.jpg"
    bad.write_bytes(b"\xff\xd8\xff" + b"0" * 40)
    good = source / "good.jpg"
    Image.new("RGB", (8, 8)).save(good)
    paths = SimpleNamespace(data_dir=str(tmp_path / "data"))
    repos = Repositories(connect(str(tmp_path / "app.db")))
    repos.sources.add("src", str(source))
    source_id = repos.sources.list_all()[0].id
    for path in (bad, good):
        repos.media.con.execute(
            "INSERT INTO media_files (source_id, rel_path, full_path, kind, size, mtime, status)"
            " VALUES (?,?,?,'image',1,1,'present')", (source_id, path.name, str(path)))
    repos.media.con.commit()
    files = [(str(bad), "image"), (str(good), "image")]

    findings = checks.run(files, {"damaged": True})
    defects.update(repos, files, findings, videos_checked=False)
    marked = defects.listing(repos)
    assert [row[1] for row in marked] == [str(bad)]

    assert defects.inside_source(repos, str(source / "defekt"))
    folder = defects.target_folder(str(tmp_path / "out"))
    assert os.path.basename(folder) == "defekt"
    done, errors, journal = mover.execute(
        repos, paths, defects.plan_move(repos, folder, [marked[0][0]]), folder, mover.REMOVE)
    assert (done, errors) == (1, []) and not bad.exists() and good.exists()
    assert defects.listing(repos) == []

    mover.undo(repos, paths, journal)
    assert bad.exists() and len(defects.listing(repos)) == 1

    Image.new("RGB", (8, 8)).save(bad)          # repaired: the mark goes away
    defects.update(repos, files, checks.run(files, {"damaged": True}), videos_checked=False)
    assert defects.listing(repos) == []
