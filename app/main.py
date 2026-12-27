# -*- coding: utf-8 -*-
"""Einstiegspunkt: python -m app.main

Startet Logging, AppContext (Pfade/Config/DB), Theme und MainWindow.

Flags:
  --cli-smoke   Kein GUI-Event-Loop: AppContext + Repositories öffnen und
                wieder schliessen (Deploy-Check / CI).
  --dark        Theme hart auf Dark (überschreibt Config beim ersten Start).
"""
from __future__ import annotations

import argparse
import logging
import sys

from app.core.logging_setup import setup_logging
from app.gui.app_context import AppContext

log = logging.getLogger("main")


def _cli_smoke(ctx: AppContext) -> int:
    # zentrale Checks
    tables = [r[0] for r in ctx.con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    ok = len(tables) >= 13
    print(f"DB: {ctx.paths.db_path}")
    print(f"Tabellen ({len(tables)}): {', '.join(tables)}")
    print(f"Config: theme={ctx.config.get('theme')} / workers="
          f"{ctx.config.get('workers')}")
    print(f"Logs: {ctx.paths.log_dir}")
    print(f"Repos: {type(ctx.repos).__name__}")
    print("SMOKE OK" if ok else "SMOKE FAIL")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Media Duplicate Manager")
    ap.add_argument("--cli-smoke", action="store_true",
                    help="GUI-losen Lauf: Kontext öffnen, prüfen, beenden")
    ap.add_argument("--dark", action="store_true", help="Dark Theme erzwingen")
    args = ap.parse_args(argv)

    ctx = AppContext()
    setup_logging(ctx.paths.log_dir)

    if args.cli_smoke:
        rc = _cli_smoke(ctx)
        ctx.close()
        return rc

    from PySide6.QtWidgets import QApplication
    from app.gui.theme import apply_theme
    from app.gui.language import apply_language
    from app.gui.main_window import MainWindow

    app = QApplication(sys.argv[:1])
    app.setApplicationName("Media Duplicate Manager")
    app.setOrganizationName("MDM")
    apply_theme(app, ctx.dark or args.dark)
    if args.dark:
        ctx.dark = True
        ctx.save_config()

    apply_language(app, ctx.config.get("language", "de"))
    app.mdm_window = MainWindow(ctx)
    app.mdm_window.show()
    log.info("GUI gestartet")
    rc = app.exec()
    ctx.close()
    return rc


if __name__ == "__main__":
    sys.exit(main())