"""Remember damaged files and plan their optional move into a "defekt" folder."""
from __future__ import annotations

import os

from app.organize.naming import clean_part
from app.organize.planner import Operation

KEY = "defect"
FOLDER_NAME = "defekt"
RED, ON_RED = "#c62828", "#ffffff"


def update(repos, files: list[tuple[str, str]], findings, videos_checked: bool) -> int:
    """Store the result of a complete "damaged" check. Returns the number marked."""
    broken = {f.path: f.message for f in findings if f.check == "damaged" and f.path}
    checked = [path for path, kind in files
               if (kind == "image" or videos_checked) and os.path.isfile(path)]
    con = repos.media.con
    with con:
        for path in checked:
            row = con.execute("SELECT id FROM media_files WHERE full_path=?"
                              " AND status='present'", (path,)).fetchone()
            if row is None:
                continue
            con.execute("DELETE FROM media_metadata WHERE file_id=? AND key=?", (row[0], KEY))
            if path in broken:
                con.execute("INSERT INTO media_metadata (file_id, key, value) VALUES (?,?,?)",
                            (row[0], KEY, broken[path]))
    return len(broken)


def listing(repos) -> list[tuple[int, str, str]]:
    """(file id, path, reason) of all marked files that are still in place."""
    return [tuple(row) for row in repos.media.con.execute(
        "SELECT m.id, m.full_path, x.value FROM media_files m JOIN media_metadata x"
        " ON x.file_id=m.id AND x.key=? WHERE m.status='present' ORDER BY m.full_path", (KEY,))]


def ids(repos) -> set[int]:
    return {row[0] for row in listing(repos)}


def per_scan(repos) -> dict[int, int]:
    """Scan number -> marked files."""
    return dict(repos.media.con.execute(
        "SELECT m.last_scan_job, COUNT(*) FROM media_files m JOIN media_metadata x"
        " ON x.file_id=m.id AND x.key=? WHERE m.status='present' GROUP BY m.last_scan_job",
        (KEY,)).fetchall())


def target_folder(chosen: str) -> str:
    chosen = os.path.abspath(chosen)
    if os.path.basename(chosen).lower() == FOLDER_NAME:
        return chosen
    return os.path.join(chosen, FOLDER_NAME)


def inside_source(repos, folder: str) -> bool:
    norm = os.path.normcase(os.path.abspath(folder)) + os.sep
    return any(norm.startswith(
        os.path.normcase(os.path.abspath(s.root_path)).rstrip("\\/") + os.sep)
        for s in repos.sources.list_all())


def plan_move(repos, folder: str, file_ids: list[int]) -> list[Operation]:
    """<folder>/<source label>/<relative path>, never an existing file."""
    sources = {s.id: s for s in repos.sources.list_all()}
    taken: set[str] = set()
    operations = []
    for file_id in file_ids:
        media = repos.media.get(file_id)
        source = sources.get(media.source_id)
        base, ext = os.path.splitext(os.path.join(
            folder, clean_part(source.label if source else "Quelle"), *media.rel_path.split("/")))
        target, number = base + ext, 1
        while os.path.normcase(target) in taken or os.path.lexists(target):
            number += 1
            target = f"{base}_{number}{ext}"
        taken.add(os.path.normcase(target))
        operations.append(Operation(file_id, media.full_path, target, media.size))
    return operations
