# MediaDuplicateManager - project handoff

State as of 2026-12-27. The user (Thomas) writes in German: answer in German.
Code, comments and tool documentation are English; UI strings are German.

## What it is
PySide6 desktop app that finds duplicate and similar images/videos (JPG, PNG, MP4, MTS)
and sorts them into a target folder. SQLite (WAL) in `data/app.db`. Overview in `README.md`
(parts of it are outdated: page count and Python path).

## Run and test (Windows)
- Python: `C:\Users\mail\AI_Coworker_Claude\Tools_Central\Python\python\python.exe`
- Start: `..\MediaDuplicateManager.bat` (modes: gui, dark, smoke, test, dashboard, init)
- Tests: `..\MediaDuplicateManager.bat test`

## Rules
- Never delete or overwrite user media. "Remove" means move into a folder.
- Every move is journaled (`data/move_journal/*.jsonl`) and can be undone.
- Back up the database before destructive database actions (`data/backup`).
- Do not commit or push unless the user asks.

## Current state
- All work since commit `2e6a3df` (0.3.0) is uncommitted. `VERSION` still says 0.2.0.
- Added: categories A-E with counts, creation dates, sorting into target folders with
  timestamp renaming and optional "keep source structure", grid viewer, keep/remove marks,
  video previews and hover playback, batch scans (kind, limit, folder), sortable duplicates
  table, history page with undo, reset of scan results, local AI start/stop box.
- GUI has 9 pages.
- Last full test run (Linux container, not Windows): 181 passed, 4 failed, 8 skipped,
  8 errors. The 12 failures/errors were judged environmental (volume identity, symlinks,
  ffmpeg.exe paths).
- Not yet tested by hand on Windows: server start/stop, undo, the newest features.

- Scan selection (`app/organize/scans.py`, `app/gui/widgets/scan_selector.py`):
  Dashboard, Duplicates, Viewer, Decisions and the sorting dialog show the current
  scan by default, more on demand. Inactive sources are hidden there.
- Sorting dialog: preview is optional (10 examples); "Ausführen" plans all files
  and asks once with source and target folders.

## Known points
- A scan that was closed with the app can stay `running` in `scan_jobs`.
- `walker.attach_source` treats a second folder on the same drive as the moved first
  source and replaces its root. The Scans page therefore uses `repos.sources.add`.
- Video (category D) matches need durations within about 0.02 s.
- Scale concern: one year alone holds 14,816 files; 4K videos reach 1 GB. Scan in batches.

## Open
1. User review on Windows, then build a Windows EXE (check data/config paths).
2. MCP server built 2026-12-27 (`app/mcp_server.py`, standard library only,
   see `docs/MCP_SERVER.md`): phase 1, plan_organize, mark_files. Open:
   start_scan, scan_progress, request_execute, image search. Original plan:
   - Optional MCP server (`app/mcp_server.py`, MCP Python SDK, stdio), planned only,
   do not build without approval:
   - Phase 1, read only: get_status, find_files, list_duplicates, get_group, get_history
   - Phase 2: start_scan, scan_progress, mark_files, plan_organize
   - Phase 3: request_execute (files move only after a click in the app)
   - Phase 4, optional: local image content search (open_clip + SigLIP 2), .mcpb package
   - No delete tools; writing tools off by default.
3. AI image search: graphics card and total photo count still unknown.
   insightface pretrained models are non-commercial only; face data is biometric.

## Language, backup, folder mark (2026-12-27)
- UI strings: German source text wrapped in `tr()` (app/core/i18n.py), English in app/core/i18n_en.py. Add both for new texts.
- Help: docs/help_de.html and docs/help.html (keep both current).
- app/organize/tag_folder.py is the only place besides mover.py that renames user folders (DubScan_ prefix, after confirmation, logged in data/folder_renames.jsonl).
- Original ranking: resolution, source priority, size, mtime, path.

## Safety check
- app/security/checks.py is read-only. Defender must always run with -DisableRemediation.
- Toggles are stored in config key "security"; Defender is off by default.
