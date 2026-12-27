# -*- coding: utf-8 -*-
"""MCP server (stdio) for MediaDuplicateManager.

Standard library only: newline-delimited JSON-RPC 2.0 on stdin/stdout.
Never moves or deletes files. The database is opened read-only; the single
writing tool (mark_files) exists only if MDM_ALLOW_WRITE is "true".

Usage:  python app/mcp_server.py
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.models import DuplicateCategory                  # noqa: E402
from app.database.repositories import Repositories             # noqa: E402
from app.organize import marks, planner, scans                 # noqa: E402

PROTOCOL = "2025-06-18"
MAX_LIMIT = 100


def allow_write() -> bool:
    return os.environ.get("MDM_ALLOW_WRITE", "").strip().lower() in ("1", "true")


def open_repos(write: bool = False) -> Repositories:
    path = Path(os.environ.get("MDM_DB") or ROOT / "data" / "app.db").resolve()
    if not path.is_file():
        raise ValueError(f"Database not found: {path}")
    con = sqlite3.connect(path.as_uri() + ("?mode=rw" if write else "?mode=ro"),
                          uri=True, timeout=5)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return Repositories(con)


def _limit(value, default: int = 20) -> int:
    return max(1, min(MAX_LIMIT, int(value or default)))


def _jobs(repos, which: str) -> set | None:
    """'current' (newest scan, like the GUI) or 'all'; active sources only."""
    entries = scans.list_scans(repos)
    if which == "all":
        return {e.job_id for e in entries}
    return scans.effective_ids(entries, None)


def _file(repos, row) -> dict:
    return {"id": row["id"], "path": row["full_path"], "kind": row["kind"],
            "bytes": row["size"], "status": row["status"],
            "mark": marks.get_mark(repos, row["id"]) or None}


def get_status(repos, args: dict) -> dict:
    con = repos.con
    jobs = _jobs(repos, args.get("scans", "current"))
    clause, values = scans.scan_clause(jobs)
    files = {kind: {"files": n, "bytes": size or 0} for kind, n, size in con.execute(
        "SELECT kind, COUNT(*), SUM(size) FROM media_files"
        f" WHERE status='present' AND {clause} GROUP BY kind", values)}
    return {
        "files": files,
        "groups_per_category": repos.groups.counts_by_category(jobs),
        "marked_for_removal": len(marks.marked_ids(repos)),
        "scans": [{"job": e.job_id, "folder": e.folder, "files": e.count,
                   "finished_utc": e.finished_at}
                  for e in scans.list_scans(repos)],
        "sources": [{"id": s.id, "label": s.label, "path": s.root_path,
                     "active": s.active} for s in repos.sources.list_all()],
    }


def find_files(repos, args: dict) -> dict:
    cond, values = [scans.active_clause()], []
    if args.get("name"):
        cond.append("instr(lower(full_path), lower(?)) > 0")
        values.append(str(args["name"]))
    if args.get("kind"):
        cond.append("kind=?")
        values.append(args["kind"])
    if args.get("mark"):
        cond.append("id IN (SELECT file_id FROM media_metadata"
                    " WHERE key='mark' AND value=?)")
        values.append(args["mark"])
    where = " AND ".join(cond)
    total = repos.con.execute(
        f"SELECT COUNT(*) FROM media_files WHERE {where}", values).fetchone()[0]
    rows = repos.con.execute(
        f"SELECT * FROM media_files WHERE {where} ORDER BY full_path"
        " LIMIT ? OFFSET ?",
        [*values, _limit(args.get("limit")), int(args.get("offset") or 0)])
    return {"total": total, "files": [_file(repos, r) for r in rows]}


def _group(repos, row, jobs) -> dict:
    return {"id": row["id"], "category": row["category"],
            "status": marks.group_status(repos, row["id"], row["decision"], jobs),
            "original_file_id": row["original_file_id"]}


def list_duplicates(repos, args: dict) -> dict:
    jobs = _jobs(repos, args.get("scans", "current"))
    category = args.get("category")
    rows, total = repos.groups.list_paged(
        int(args.get("offset") or 0), _limit(args.get("limit")),
        category=DuplicateCategory(category) if category else None,
        only_pending=bool(args.get("only_open")),
        kind=args.get("kind") or "", job_ids=jobs)
    return {"total": total, "groups": [_group(repos, r, jobs) for r in rows]}


def get_group(repos, args: dict) -> dict:
    group_id = int(args["group_id"])
    row = repos.groups.get(group_id)
    if row is None:
        raise ValueError(f"No group with id {group_id}")
    members = repos.con.execute(
        "SELECT m.* FROM duplicate_members d JOIN media_files m ON m.id=d.file_id"
        f" WHERE d.group_id=? AND {scans.active_clause('m.')} ORDER BY m.id",
        (group_id,))
    return {**_group(repos, row, None),
            "members": [_file(repos, r) for r in members]}


def get_history(repos, args: dict) -> dict:
    limit = _limit(args.get("limit"))
    decisions = [dict(r) for r in repos.con.execute(
        "SELECT group_id, file_id, kind, original_file_id, created_at"
        " FROM user_decisions ORDER BY id DESC LIMIT ?", (limit,))]
    folder = ROOT / "data" / "move_journal"
    journals = sorted(folder.glob("*.jsonl*"), reverse=True)[:limit]
    moves = []
    for path in journals:
        with open(path, encoding="utf-8") as handle:
            moves.append({"journal": path.name, "lines": sum(1 for _ in handle),
                          "undone": path.name.endswith(".undone")})
    return {"decisions": decisions, "move_journals": moves}


def plan_organize(repos, args: dict) -> dict:
    """Preview of the sorting dialog with a few examples. Changes nothing."""
    def setting(key: str, fallback: str) -> str:
        row = repos.con.execute(
            "SELECT value FROM application_settings WHERE key=?", (key,)).fetchone()
        return row[0] if row else fallback

    target = args.get("target") or setting("organize_target", "")
    if not target:
        raise ValueError("No target folder given and none saved in the app.")
    jobs = _jobs(repos, args.get("scans", "current"))
    scope = args.get("scope") or planner.SCOPE_UNIQUE
    files = planner.select_files(repos, scope, job_ids=jobs)
    operations, skipped = planner.plan(
        files[:50], target, setting("organize_folder", "[Y]/[M].[Y]"),
        setting("organize_name", "[N]"),
        source_labels={s.id: s.label for s in repos.sources.list_all()},
        several=len({f.source_id for f in files}) > 1)
    return {"note": "Preview only, nothing was moved. Run it in the app.",
            "selected_files": len(files),
            "selected_bytes": sum(f.size for f in files),
            "target": target, "skipped_in_sample": skipped,
            "examples": [{"from": o.source, "to": o.target}
                         for o in operations[:_limit(args.get("examples"), 5)]]}


def mark_files(repos, args: dict) -> dict:
    """Set 'remove' / 'keep' / '' marks. Every group keeps at least one file."""
    ids = sorted({int(i) for i in args["file_ids"]})
    mark = args["mark"]
    if mark not in (marks.REMOVE, marks.KEEP, "none"):
        raise ValueError("mark must be 'remove', 'keep' or 'none'")
    if not ids or len(ids) > 500:
        raise ValueError("Give 1 to 500 file ids.")
    unknown = [i for i in ids if repos.media.get(i) is None]
    if unknown:
        raise ValueError(f"Unknown file ids: {unknown}")
    if mark == marks.REMOVE:
        after = set(marks.marked_ids(repos)) | set(ids)
        holders = ",".join("?" * len(ids))
        groups = [r[0] for r in repos.con.execute(
            "SELECT DISTINCT group_id FROM duplicate_members"
            f" WHERE file_id IN ({holders})", ids)]
        for group_id in groups:
            left = [r[0] for r in repos.con.execute(
                "SELECT m.id FROM duplicate_members d JOIN media_files m"
                " ON m.id=d.file_id WHERE d.group_id=? AND m.status='present'",
                (group_id,))]
            if left and all(i in after for i in left):
                raise ValueError(f"Refused: group {group_id} would keep no file."
                                 " Nothing was changed.")
    for file_id in ids:
        marks.set_mark(repos, file_id, "" if mark == "none" else mark)
    return {"changed": len(ids), "mark": mark}


def _schema(props: dict, required: list | None = None) -> dict:
    return {"type": "object", "properties": props, "required": required or []}


_INT = {"type": "integer"}
_STR = {"type": "string"}
_SCANS = {"type": "string", "enum": ["current", "all"]}
_KIND = {"type": "string", "enum": ["image", "video"]}

# name: (function, writes, description, input schema)
TOOLS = {
    "get_status": (get_status, False,
                   "File, group, scan and source overview.",
                   _schema({"scans": _SCANS})),
    "find_files": (find_files, False,
                   "Search files of active sources by path part, kind or mark.",
                   _schema({"name": _STR, "kind": _KIND, "limit": _INT,
                            "offset": _INT, "mark": {"type": "string",
                                                     "enum": ["remove", "keep"]}})),
    "list_duplicates": (list_duplicates, False,
                        "Duplicate groups. A exact, B optical, C similar,"
                        " D video, E manual check.",
                        _schema({"category": {"type": "string",
                                              "enum": list("ABCDE")},
                                 "kind": _KIND, "scans": _SCANS,
                                 "only_open": {"type": "boolean"},
                                 "limit": _INT, "offset": _INT})),
    "get_group": (get_group, False, "One duplicate group with its files.",
                  _schema({"group_id": _INT}, ["group_id"])),
    "get_history": (get_history, False,
                    "Recent decisions and move journals.",
                    _schema({"limit": _INT})),
    "plan_organize": (plan_organize, False,
                      "Preview sorting into the target folder. Moves nothing.",
                      _schema({"target": _STR, "scans": _SCANS, "examples": _INT,
                               "scope": {"type": "string",
                                         "enum": ["unique",
                                                  "duplicates"]}})),
    "mark_files": (mark_files, True,
                   "Mark files 'remove' or 'keep' ('none' clears). Only sets a"
                   " mark, the user moves the files in the app.",
                   _schema({"file_ids": {"type": "array", "items": _INT},
                            "mark": {"type": "string",
                                     "enum": ["remove", "keep", "none"]}},
                           ["file_ids", "mark"])),
}


def visible_tools() -> dict:
    return {n: t for n, t in TOOLS.items() if allow_write() or not t[1]}


def call_tool(name: str, args: dict) -> dict:
    tool = visible_tools().get(name)
    if tool is None:
        raise ValueError(f"Unknown or disabled tool: {name}")
    repos = open_repos(write=tool[1])
    try:
        return tool[0](repos, args)
    finally:
        repos.con.close()


def handle(message: dict) -> dict | None:
    """Answer for one JSON-RPC message; None for notifications."""
    method, ident = message.get("method"), message.get("id")
    if ident is None:
        return None
    reply = {"jsonrpc": "2.0", "id": ident}
    params = message.get("params") or {}
    if method == "initialize":
        reply["result"] = {
            "protocolVersion": params.get("protocolVersion") or PROTOCOL,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "media-duplicate-manager", "version": "0.1.0"}}
    elif method == "ping":
        reply["result"] = {}
    elif method == "tools/list":
        reply["result"] = {"tools": [
            {"name": name, "description": t[2], "inputSchema": t[3],
             "annotations": {"readOnlyHint": not t[1]}}
            for name, t in visible_tools().items()]}
    elif method == "tools/call":
        try:
            data = call_tool(params.get("name", ""), params.get("arguments") or {})
            text, failed = json.dumps(data, ensure_ascii=False, default=str), False
        except Exception as error:          # reported to the model, not fatal
            text, failed = f"{type(error).__name__}: {error}", True
        reply["result"] = {"content": [{"type": "text", "text": text}],
                           "isError": failed}
    else:
        reply["error"] = {"code": -32601, "message": f"Unknown method: {method}"}
    return reply


def main() -> None:
    out = sys.stdout.buffer
    sys.stdout = sys.stderr                 # stray prints must not break the pipe
    for line in sys.stdin.buffer:
        if not line.strip():
            continue
        try:
            answer = handle(json.loads(line.decode("utf-8")))
        except (ValueError, AttributeError):
            answer = {"jsonrpc": "2.0", "id": None,
                      "error": {"code": -32700, "message": "Parse error"}}
        if answer is not None:
            out.write(json.dumps(answer).encode("utf-8") + b"\n")
            out.flush()


if __name__ == "__main__":
    main()
