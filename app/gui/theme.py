# -*- coding: utf-8 -*-
"""Light-/Dark-Theme (QSS) für den Media Duplicate Manager."""
from __future__ import annotations

LIGHT = {
    "bg": "#f2f4f7", "panel": "#ffffff", "panel2": "#e9edf2",
    "line": "#c9d2dc", "tx": "#1d2530", "dim": "#5d6b7a",
    "acc": "#2f7fd4", "acc2": "#e3eefb", "ok": "#2e9e5b",
    "warn": "#c98a1b", "bad": "#c74b4b",
}
DARK = {
    "bg": "#12161c", "panel": "#1a2029", "panel2": "#141a22",
    "line": "#2a3340", "tx": "#d7dee8", "dim": "#8b98a8",
    "acc": "#4ea1ff", "acc2": "#1c2c42", "ok": "#3fb96a",
    "warn": "#e0b34c", "bad": "#e05c5c",
}

QSS = """
* {{ font-size: 13px; }}
QMainWindow, QWidget {{ background: {bg}; color: {tx}; }}
QToolBar#SideBar {{ background: {panel}; border-right: 1px solid {line}; width: 56px; }}
QToolButton#NavBtn {{
    background: transparent; border: none; border-radius: 8px;
    padding: 10px 6px; color: {dim};
}}
QToolButton#NavBtn:hover {{ background: {panel2}; color: {tx}; }}
QToolButton#NavBtn:checked {{ background: {acc2}; color: {acc}; }}
QGroupBox {{
    background: {panel}; border: 1px solid {line}; border-radius: 8px;
    margin-top: 12px; padding-top: 8px; font-weight: 600;
}}
QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 6px;
    color: {dim}; }}
QTableView, QListView, QPlainTextEdit, QTextEdit {{
    background: {panel2}; alternate-background-color: {panel};
    border: 1px solid {line}; border-radius: 6px; selection-background-color: {acc2};
    selection-color: {tx};
}}
QHeaderView::section {{
    background: {panel}; border: none; border-bottom: 1px solid {line};
    padding: 5px 8px; color: {dim}; font-weight: 600;
}}
QPushButton {{
    background: {panel}; border: 1px solid {line}; border-radius: 6px;
    padding: 5px 14px;
}}
QPushButton:hover {{ border-color: {acc}; }}
QPushButton:pressed {{ background: {acc2}; }}
QPushButton:default {{ border-color: {acc}; color: {acc}; }}
QPushButton#Primary {{ background: {acc}; color: #ffffff; border: none; }}
QPushButton#Primary:hover {{ background: {acc}; }}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background: {panel2}; border: 1px solid {line}; border-radius: 6px;
    padding: 4px 8px; selection-background-color: {acc};
}}
QCheckBox::indicator {{ width: 14px; height: 14px; }}
QProgressBar {{
    background: {panel2}; border: 1px solid {line}; border-radius: 6px;
    text-align: center; color: {tx}; height: 16px;
}}
QProgressBar::chunk {{ background: {acc}; border-radius: 5px; }}
QStatusBar {{ background: {panel}; border-top: 1px solid {line}; color: {dim}; }}
QTabBar::tab {{
    background: {panel}; border: 1px solid {line}; border-radius: 6px;
    padding: 5px 14px; margin-right: 4px; color: {dim};
}}
QTabBar::tab:selected {{ color: {acc}; border-color: {acc}; }}
QSlider::groove:horizontal {{ height: 6px; background: {panel2}; border-radius: 3px; }}
QSlider::sub-page:horizontal {{ background: {acc}; border-radius: 3px; }}
QGraphicsView {{ background: {panel2}; border: 1px solid {line}; border-radius: 6px; }}
"""


def stylesheet(dark: bool) -> str:
    c = DARK if dark else LIGHT
    return QSS.format(**c)


def apply_theme(app, dark: bool) -> None:
    app.setStyleSheet(stylesheet(dark))