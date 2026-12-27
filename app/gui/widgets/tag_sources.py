# -*- coding: utf-8 -*-
"""Ask before source folders are renamed with the DubScan_ prefix."""
from __future__ import annotations

from PySide6.QtWidgets import QMessageBox, QWidget

from app.core.i18n import tr
from app.organize import tag_folder


def offer_tag(parent: QWidget, ctx, sources) -> bool:
    """Rename the given sources after a yes. True if something changed."""
    todo = [s for s in sources if not tag_folder.is_tagged(s.root_path)]
    if not todo:
        return False
    possible = [s for s in todo if not tag_folder.blocked(s.root_path)]
    skipped = "".join(f"\n{s.root_path}: {tag_folder.blocked(s.root_path)}"
                      for s in todo if s not in possible)
    if not possible:
        QMessageBox.information(parent, tr("Ordner kennzeichnen"),
                                tr("Nicht möglich:") + skipped)
        return False
    lines = "\n".join(f"{s.root_path}  →  {tag_folder.target(s.root_path, True)}"
                      for s in possible)
    text = tr("Quellordner als erfasst kennzeichnen (umbenennen)?\n\n{}").format(lines)
    if skipped:
        text += "\n\n" + tr("Nicht möglich:") + skipped
    if QMessageBox.question(parent, tr("Ordner kennzeichnen"), text) != QMessageBox.Yes:
        return False
    errors = []
    for source in possible:
        try:
            tag_folder.rename(ctx.repos, ctx.paths, source.id)
        except OSError as error:
            errors.append(f"{source.root_path}: {error}")
    if errors:
        QMessageBox.warning(parent, tr("Ordner kennzeichnen"), "\n".join(errors))
    return True
