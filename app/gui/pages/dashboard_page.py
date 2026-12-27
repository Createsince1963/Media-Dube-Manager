# -*- coding: utf-8 -*-
"""Dashboard-Seite: KPI-Kacheln, Fortschritt, letzte Jobs, Schnellstarts."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QProgressBar, QPushButton,
    QScrollArea, QVBoxLayout, QWidget,
)

from app.gui.app_context import AppContext
from app.gui.theme import STRIPES
from app.organize import scans
from app.core.i18n import tr


CATEGORIES = {
    "A": "exakt gleich", "B": "optisch gleich", "C": "ähnlich",
    "D": "Video", "E": "manuell prüfen",
}


def _num(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def _kpi(label: str, value: str, hint: str, color: str) -> QWidget:
    """Card with a coloured accent stripe on the left."""
    card = QFrame()
    card.setObjectName("Card")
    row = QHBoxLayout(card)
    row.setContentsMargins(10, 10, 12, 10)
    row.setSpacing(12)
    stripe = QFrame()
    stripe.setFixedWidth(4)
    stripe.setStyleSheet(f"background:{color}; border-radius:2px;")
    row.addWidget(stripe)
    lay = QVBoxLayout()
    lay.setSpacing(2)
    for text, name in ((label.upper(), "Dim"), (value, "CardValue"),
                       (hint, "Dim")):
        lbl = QLabel(text)
        lbl.setObjectName(name)
        lay.addWidget(lbl)
    row.addLayout(lay, 1)
    return card


class DashboardPage(QWidget):
    goto_scans = Signal()
    goto_sources = Signal()
    goto_duplicates = Signal()

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx

        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)

        body = QWidget()
        scroll.setWidget(body)
        lay = QVBoxLayout(body)

        # KPI-Raster
        self.kpi_grid = QGridLayout()
        self.kpi_grid.setSpacing(10)
        lay.addLayout(self.kpi_grid)

        # Fortschritt
        prog_box = QGroupBox(tr("Fortschritt"))
        p = QVBoxLayout(prog_box)
        self.bar_ph = QProgressBar()
        self.bar_gr = QProgressBar()
        for b in (self.bar_ph, self.bar_gr):
            p.addWidget(b)
        lay.addWidget(prog_box)

        cat_box = QGroupBox(tr("Gruppen nach Kategorie"))
        c = QVBoxLayout(cat_box)
        self.cat_bars: dict[str, QProgressBar] = {}
        for key in CATEGORIES:
            bar = QProgressBar()
            self.cat_bars[key] = bar
            c.addWidget(bar)
        lay.addWidget(cat_box)

        # Letzte Jobs
        job_box = QGroupBox(tr("Letzte Scan-Jobs"))
        j = QVBoxLayout(job_box)
        self.job_labels: list[QLabel] = []
        lay.addWidget(job_box)
        self._job_box_layout = j

        # Schnellstarts
        btns = QHBoxLayout()
        b_scan = QPushButton(tr("Scan starten"))
        b_scan.setObjectName("Primary")
        b_scan.clicked.connect(self.goto_scans)
        b_src = QPushButton(tr("Quellen verwalten"))
        b_src.clicked.connect(self.goto_sources)
        b_dup = QPushButton(tr("Dubletten ansehen"))
        b_dup.clicked.connect(self.goto_duplicates)
        lay.addStretch(1)
        for b in (b_scan, b_src, b_dup):
            b.setMinimumWidth(220)
            btns.addWidget(b)
        btns.addStretch(1)
        lay.addLayout(btns)

        self.refresh()

    # ------------------------------------------------------------------ Refresh
    def refresh(self) -> None:
        r = self.ctx.repos
        job_ids = self.ctx.scan_filter()
        totals = r.media.size_totals(job_ids=job_ids)
        img_n = totals.get("image", (0, 0))[0]
        vid_n = totals.get("video", (0, 0))[0]
        size_gb = sum(b for _c, b in totals.values()) / 1024 ** 3
        groups = (r.groups.count() if job_ids is None
                  else r.groups.list_paged(0, 0, job_ids=job_ids)[1])
        pending = r.groups.list_paged(0, 0, None, True, job_ids=job_ids)[1]
        sources = len(r.sources.list_active())
        by_cat = r.groups.counts_by_category(job_ids)
        kpis = [
            (tr("Bilder"), _num(img_n), tr('in {} Quelle(n)').format(sources)),
            ("Videos", _num(vid_n),
             tr('{:.1f} GB gesamt').format(size_gb).replace(".", ",")),
            (tr("Dublettengruppen"), _num(groups),
             " · ".join(f"{k}: {v}" for k, v in sorted(by_cat.items()))
             or tr("noch keine")),
            (tr("Offen"), _num(pending), tr("ohne Entscheidung")),
            (tr("Entschieden"), _num(groups - pending), tr("Gruppen")),
            (tr("Fehlende Dateien"), _num(r.media.missing_count(active_only=True)),
             tr("aktive Quellen, alle Scans")),
            (tr("Scan-Fehler"),
             _num(sum(r.errors.count_by_stage().values())), tr("alle Scans, siehe Protokolle")),
            (tr("Quellen"), _num(sources), tr("maximal 4")),
        ]
        while self.kpi_grid.count():
            item = self.kpi_grid.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        for i, (label, value, hint) in enumerate(kpis):
            self.kpi_grid.addWidget(
                _kpi(label, value, hint, STRIPES[i % 4]), i // 4, i % 4)

        analysed_ids = {row[0] for row in r.phash.iter_all()}
        if job_ids is not None:
            analysed_ids &= scans.file_ids(r, job_ids)
        analysed = len(analysed_ids)
        for bar, text, value, total in (
                (self.bar_ph, tr("Bilder analysiert"), analysed, img_n),
                (self.bar_gr, tr("Gruppen entschieden"), groups - pending, groups)):
            bar.setMaximum(max(total, 1))
            bar.setValue(min(value, total))
            bar.setFormat(f"{text}: {_num(value)} / {_num(total)}")

        for key, name in ((k, tr(v)) for k, v in CATEGORIES.items()):
            n = by_cat.get(key, 0)
            bar = self.cat_bars[key]
            bar.setMaximum(max(groups, 1))
            bar.setValue(n)
            bar.setFormat(f"{key} · {name}: {_num(n)}")

        # Jobs
        while self._job_box_layout.count():
            item = self._job_box_layout.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        self.job_labels.clear()
        for job in [j for j in r.jobs.list_recent(500)
                    if j.id in job_ids][:12]:
            lbl = QLabel(
                tr('Job #{} · {} · Phase {} · gefunden {} · gehasht {} · Fehler {}').format(job.id, job.status.value, job.phase.value, job.files_found, job.files_hashed, job.files_error))
            self._job_box_layout.addWidget(lbl)
            self.job_labels.append(lbl)
        if not self.job_labels:
            self._job_box_layout.addWidget(QLabel(tr("Noch keine Jobs.")))