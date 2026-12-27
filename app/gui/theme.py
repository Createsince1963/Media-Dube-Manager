# -*- coding: utf-8 -*-
"""Light/dark theme (QSS). The dark design follows the "Local AI" app."""
from __future__ import annotations

LIGHT = {
    "bg": "#f2f5fb", "bg2": "#e4eaf8", "panel": "#ffffff", "panel2": "#f7f9fd",
    "line": "#c9d3ea", "tx": "#16203a", "dim": "#5d6b8a", "btn": "#ffffff",
    "acc": "#1f8fd0", "sel1": "#cfeaf8", "sel2": "#ddd6fb",
    "pri1": "#1596c4", "pri2": "#6d52d9",
}
DARK = {
    "bg": "#04080f", "bg2": "#122048", "panel": "#111c36", "panel2": "#0d1630",
    "line": "#26326f", "tx": "#e6ecf8", "dim": "#8593b5", "btn": "#101a38",
    "acc": "#23d0ee", "sel1": "#133964", "sel2": "#392a79",
    "pri1": "#133a63", "pri2": "#392a7a",
}
# Accent stripes of the KPI cards
STRIPES = ("#22c55e", "#23d0ee", "#60a5fa", "#885df6")

QSS = """
* {{ font-size: 14px; }}
QWidget {{ color: {tx}; }}
QMainWindow, QDialog, QMessageBox {{ background: {bg}; }}
QWidget#Root {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                stop:0 {bg}, stop:1 {bg2});
}}
QLabel, QCheckBox {{ background: transparent; }}
QListWidget::indicator, QTableView::indicator {{
    width: 14px; height: 14px; border: 1px solid {acc}; border-radius: 3px;
}}
QListWidget::indicator:checked, QTableView::indicator:checked {{ background: {acc}; }}
QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
QLabel#Logo {{ font-size: 24px; font-weight: 800; }}
QLabel#LogoSub, QLabel#Dim {{ color: {dim}; font-size: 12px; }}
QToolButton#NavBtn {{
    background: {btn}; border: 1px solid {line}; border-radius: 9px;
    padding: 8px 10px; color: {dim}; font-weight: 600;
}}
QToolButton#NavBtn:hover {{ color: {tx}; border-color: {acc}; }}
QToolButton#NavBtn:checked {{
    color: {tx}; border-color: {acc};
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                                stop:0 {sel1}, stop:1 {sel2});
}}
QGroupBox {{
    background: {panel}; border: 1px solid {line}; border-radius: 10px;
    margin-top: 20px; padding: 10px 8px 8px 8px; font-weight: 600;
}}
QGroupBox::title {{ subcontrol-origin: margin; left: 4px; top: 2px; color: {dim}; }}
QFrame#Card {{
    background: {panel}; border: 1px solid {line}; border-radius: 10px;
}}
QFrame#TileOriginal, QFrame#TileCopy {{
    background: {panel2}; border: 2px solid #22c55e; border-radius: 10px;
    padding: 4px;
}}
QFrame#TileCopy {{ border-color: #f59e0b; }}
QTabWidget::pane {{ border: 1px solid {line}; border-radius: 8px; }}
QTabBar::tab {{
    background: {btn}; color: {tx}; border: 1px solid {line};
    padding: 7px 18px; margin-right: 4px; border-radius: 8px;
}}
QTabBar::tab:selected {{ border-color: {acc}; background: {sel1}; }}
QPushButton#Keep:checked {{ background: #15803d; color: #ffffff; border-color: #22c55e; }}
QPushButton#Remove:checked {{ background: #b91c1c; color: #ffffff; border-color: #ef4444; }}
QLabel#CardValue {{ font-size: 26px; font-weight: 700; }}
QTableView, QTableWidget, QListView, QPlainTextEdit, QTextEdit {{
    background: {panel2}; alternate-background-color: {panel};
    border: 1px solid {line}; border-radius: 8px; gridline-color: {line};
    selection-background-color: {sel1}; selection-color: {tx};
}}
QHeaderView {{ background: {panel}; }}
QHeaderView::section, QTableCornerButton::section {{
    background: {panel}; border: none; border-bottom: 1px solid {line};
    padding: 6px 8px; color: {dim}; font-weight: 600;
}}
QPushButton {{
    background: {btn}; border: 1px solid {line}; border-radius: 9px;
    padding: 7px 16px; font-weight: 600;
}}
QPushButton:hover {{ border-color: {acc}; }}
QPushButton:pressed {{ background: {sel1}; }}
QPushButton:disabled {{ color: {dim}; }}
QPushButton#Primary {{
    color: #ffffff; border: 1px solid {acc};
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                                stop:0 {pri1}, stop:1 {pri2});
}}
QPushButton#Primary:disabled {{ color: {dim}; border-color: {line}; background: {btn}; }}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background: {panel2}; border: 1px solid {line}; border-radius: 8px;
    padding: 6px 10px; selection-background-color: {sel1};
}}
QComboBox QAbstractItemView {{ background: {panel2}; border: 1px solid {line}; }}
QProgressBar {{
    background: {panel2}; border: 1px solid {line}; border-radius: 8px;
    text-align: center; color: {tx}; min-height: 18px;
}}
QProgressBar::chunk {{
    border-radius: 7px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                                stop:0 #23d0ee, stop:1 #885df6);
}}
QStatusBar {{ background: {bg2}; color: {dim}; }}
QSplitter::handle {{ background: transparent; width: 8px; }}
QScrollBar:vertical {{ background: transparent; width: 10px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; }}
QScrollBar::handle {{ background: {line}; border-radius: 5px; min-height: 24px; min-width: 24px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QSlider::groove:horizontal {{ height: 6px; background: {panel2}; border-radius: 3px; }}
QSlider::sub-page:horizontal {{ background: {acc}; border-radius: 3px; }}
QSlider::handle:horizontal {{ background: {tx}; width: 12px; margin: -4px 0; border-radius: 6px; }}
QGraphicsView {{ background: {panel2}; border: 1px solid {line}; border-radius: 10px; }}
QToolTip {{ background: {panel}; color: {tx}; border: 1px solid {acc}; }}
"""


def stylesheet(dark: bool) -> str:
    c = DARK if dark else LIGHT
    return QSS.format(**c)


def apply_theme(app, dark: bool) -> None:
    app.setStyleSheet(stylesheet(dark))
