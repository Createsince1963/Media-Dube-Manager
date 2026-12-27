# -*- coding: utf-8 -*-
"""Dashboard-Seite: KPI-Kacheln, Fortschritt, letzte Jobs, Schnellstarts."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QGridLayout, QGroupBox, QHBoxLayout, QLabel, QProgressBar, QPushButton,
    QScrollArea, QVBoxLayout, QWidget,
)

from app.gui.app_context import AppContext
from app.core.models import MediaKind


def _kpi(label: str, value: str) -> QWidget:
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(8, 6, 8, 6)
    n = QLabel(value)
    n.setStyleSheet("font-size:18px; font-weight:600;")
    l = QLabel(label)
    l.setStyleSheet("font-size:11px;")
    lay.addWidget(n)
    lay.addWidget(l)
    return w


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
        kpi_box = QGroupBox("Kennzahlen")
        self.kpi_grid = QGridLayout(kpi_box)
        lay.addWidget(kpi_box)

        # Fortschritt
        prog_box = QGroupBox("Fortschritt")
        p = QVBoxLayout(prog_box)
        self.bar_sha = QProgressBar(); self.bar_sha.setFormat("SHA-256: %v / %m")
        self.bar_ph = QProgressBar(); self.bar_ph.setFormat("Perzeptual: %v / %m")
        self.bar_gr = QProgressBar(); self.bar_gr.setFormat("Gruppen-Mitglieder: %v / %m")
        for b in (self.bar_sha, self.bar_ph, self.bar_gr):
            p.addWidget(b)
        lay.addWidget(prog_box)

        # Letzte Jobs
        job_box = QGroupBox("Letzte Scan-Jobs")
        j = QVBoxLayout(job_box)
        self.job_labels: list[QLabel] = []
        lay.addWidget(job_box)
        self._job_box_layout = j

        # Schnellstarts
        btns = QHBoxLayout()
        b_scan = QPushButton("Scan starten")
        b_scan.setObjectName("Primary")
        b_scan.clicked.connect(self.goto_scans)
        b_src = QPushButton("Quellen verwalten")
        b_src.clicked.connect(self.goto_sources)
        b_dup = QPushButton("Dubletten ansehen")
        b_dup.clicked.connect(self.goto_duplicates)
        btns.addWidget(b_scan)
        btns.addWidget(b_src)
        btns.addWidget(b_dup)
        btns.addStretch(1)
        lay.addLayout(btns)

        self.refresh()

    # ------------------------------------------------------------------ Refresh
    def refresh(self) -> None:
        r = self.ctx.repos
        totals = r.media.size_totals()
        img_n = totals.get("image", (0, 0))[0]
        vid_n = totals.get("video", (0, 0))[0]
        n_img = max(img_n, 1)
        kpis = [
            ("Quellen", str(len(r.sources.list_all()))),
            ("Bilder", f"{img_n:,}".replace(",", ".")),
            ("Videos", f"{vid_n:,}".replace(",", ".")),
            ("Gehasht", f"{min(r.media.count(), n_img):,}"),
            ("Gruppen", f"{r.groups.count():,}"),
            ("Entscheidungen", f"{len(r.decisions.list_paged(0, 1)[0]):,}"),
            ("Fehlend", f"{r.media.missing_count():,}"),
            ("Scan-Fehler", f"{sum(r.errors.count_by_stage().values()):,}"),
        ]
        while self.kpi_grid.count():
            item = self.kpi_grid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for i, (label, value) in enumerate(kpis):
            self.kpi_grid.addWidget(_kpi(label, value), i // 4, i % 4)

        self.bar_sha.setMaximum(n_img)
        self.bar_sha.setValue(img_n)
        self.bar_ph.setMaximum(n_img)
        self.bar_ph.setValue(len(list(r.phash.iter_all())))
        members = r.groups.count()
        self.bar_gr.setMaximum(max(members, 1))
        self.bar_gr.setValue(members)

        # Jobs
        while self._job_box_layout.count():
            item = self._job_box_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.job_labels.clear()
        for job in r.jobs.list_recent(5):
            lbl = QLabel(
                f"Job #{job.id} · {job.status.value} · Phase {job.phase.value} · "
                f"gefunden {job.files_found} · gehasht {job.files_hashed} · "
                f"Fehler {job.files_error}")
            self._job_box_layout.addWidget(lbl)
            self.job_labels.append(lbl)
        if not self.job_labels:
            self._job_box_layout.addWidget(QLabel("Noch keine Jobs."))