# -*- coding: utf-8 -*-
"""Einstellungen: Scan-/Analysis-Defaults, Schwellen, FFmpeg, KI, Theme."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractSpinBox, QScrollArea, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QSpinBox,
    QVBoxLayout, QWidget,
)

from app.gui.app_context import AppContext
from app.gui.widgets.local_ai_box import LocalAiBox
from app.core.i18n import tr


class SettingsPage(QWidget):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.on_theme_changed = None  # Callback(dark: bool)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)
        host = QWidget()
        center = QHBoxLayout(host)
        body = QWidget()
        body.setMaximumWidth(960)
        center.addStretch(1)
        center.addWidget(body, 100)
        center.addStretch(1)
        scroll.setWidget(host)
        lay = QVBoxLayout(body)

        cfg = ctx.config
        # Scan
        scan_box = QGroupBox(tr("Scan && Analyse"))
        f = QFormLayout(scan_box)
        self.sp_workers = QSpinBox(); self.sp_workers.setRange(1, 32)
        self.sp_workers.setValue(int(cfg.get("workers", 4)))
        f.addRow(tr("Parallel-Worker:"), self.sp_workers)
        self.sp_block = QSpinBox(); self.sp_block.setRange(1, 64)
        self.sp_block.setValue(int(cfg.get("hash_block_mib", 4)))
        f.addRow(tr("Hash-Block (MiB):"), self.sp_block)
        self.sp_batch = QSpinBox(); self.sp_batch.setRange(50, 5000)
        self.sp_batch.setValue(int(cfg.get("batch_size", 500)))
        f.addRow(tr("Batch-Größe:"), self.sp_batch)
        lay.addWidget(scan_box)

        # Schwellen
        th_box = QGroupBox(tr("Dubletten-Schwellen"))
        f2 = QFormLayout(th_box)
        self.sp_ident = QSpinBox(); self.sp_ident.setRange(0, 20)
        self.sp_ident.setValue(int(cfg.get("identical_max_hamming", 5)))
        f2.addRow(tr("Identisch (dHash/pHash ≤):"), self.sp_ident)
        self.sp_sim = QSpinBox(); self.sp_sim.setRange(0, 30)
        self.sp_sim.setValue(int(cfg.get("similar_max_hamming", 10)))
        f2.addRow(tr("Ähnlich (≤):"), self.sp_sim)
        self.sp_frames = QSpinBox(); self.sp_frames.setRange(4, 64)
        self.sp_frames.setValue(int(cfg.get("video_frame_samples", 12)))
        f2.addRow(tr("Video-Frames:"), self.sp_frames)
        self.sp_tol = QDoubleSpinBox(); self.sp_tol.setDecimals(3)
        self.sp_tol.setRange(0.0, 0.2)
        self.sp_tol.setValue(float(cfg.get("video_duration_tolerance", 0.02)))
        f2.addRow(tr("Dauer-Toleranz:"), self.sp_tol)
        self.sp_bucket = QSpinBox(); self.sp_bucket.setRange(2, 1000)
        self.sp_bucket.setValue(int(cfg.get("bucket_limit", 50)))
        f2.addRow(tr("Bucket-Limit (→ E):"), self.sp_bucket)
        lay.addWidget(th_box)

        # FFmpeg
        ff_box = QGroupBox("FFmpeg")
        f3 = QHBoxLayout(ff_box)
        self.ed_ffmpeg = QLineEdit(cfg.ffmpeg_dir)
        f3.addWidget(self.ed_ffmpeg, 1)
        self.btn_ff = QPushButton("…")
        self.btn_ff.setFixedWidth(36)
        f3.addWidget(self.btn_ff)
        self.btn_ff_test = QPushButton(tr("Testen"))
        f3.addWidget(self.btn_ff_test)
        self.lbl_ff = QLabel(
            "✓" if ctx.ffmpeg_ok else
            tr("nicht gefunden – Videos laufen über OpenCV") if ctx.config.video_ok
            else tr("nicht gefunden"))
        f3.addWidget(self.lbl_ff)
        lay.addWidget(ff_box)

        # Local AI control
        self.local_ai = LocalAiBox(ctx, self._use_engine)
        lay.addWidget(self.local_ai)

        # KI
        ai_box = QGroupBox(tr("KI (optional — nur Bewertung, nie Erkennung)"))
        f4 = QFormLayout(ai_box)
        ai = cfg.ai
        self.chk_ai = QCheckBox("aktiviert")
        self.chk_ai.setChecked(bool(ai.get("enabled")))
        f4.addRow(self.chk_ai)
        self.ed_ai_url = QLineEdit(str(ai.get("base_url", "")))
        f4.addRow(tr("Base-URL:"), self.ed_ai_url)
        self.ed_ai_model = QLineEdit(str(ai.get("model", "")))
        f4.addRow(tr("Modell:"), self.ed_ai_model)
        self.sp_ai_to = QSpinBox(); self.sp_ai_to.setRange(5, 600)
        self.sp_ai_to.setValue(int(ai.get("timeout_s", 60)))
        f4.addRow("Timeout (s):", self.sp_ai_to)
        self.chk_vision = QCheckBox(tr("Vision-Fähig"))
        self.chk_vision.setChecked(bool(ai.get("supports_vision", True)))
        f4.addRow(self.chk_vision)
        self.btn_ai_test = QPushButton(tr("Verbindung testen"))
        f4.addRow(self.btn_ai_test)
        self.lbl_ai = QLabel("")
        f4.addRow(self.lbl_ai)
        lay.addWidget(ai_box)

        # Theme + Speichern
        bottom = QHBoxLayout()
        self.cmb_theme = QComboBox()
        self.cmb_theme.addItem(tr("Hell"), "light")
        self.cmb_theme.addItem(tr("Dunkel"), "dark")
        self.cmb_theme.setCurrentIndex(1 if ctx.dark else 0)
        bottom.addWidget(QLabel("Theme:"))
        bottom.addWidget(self.cmb_theme)
        bottom.addStretch(1)
        self.btn_save = QPushButton(tr("Speichern"))
        self.btn_save.setObjectName("Primary")
        bottom.addWidget(self.btn_save)
        lay.addLayout(bottom)
        lay.addStretch(1)

        for spin in body.findChildren(QAbstractSpinBox):
            spin.setMaximumWidth(220)
        self.btn_ff.clicked.connect(self._pick_ffmpeg)
        self.btn_ff_test.clicked.connect(self._test_ffmpeg)
        self.btn_ai_test.clicked.connect(self._test_ai)
        self.btn_save.clicked.connect(self._save)
        self.cmb_theme.currentIndexChanged.connect(self._theme_changed)

    # ------------------------------------------------------------------ Aktionen
    def _use_engine(self, url: str, model: str) -> None:
        self.ed_ai_url.setText(url)
        self.ed_ai_model.setText(model)
        self.chk_ai.setChecked(True)
        self.lbl_ai.setText(tr("Übernommen. Bitte „Speichern“."))

    def _theme_changed(self) -> None:
        dark = self.cmb_theme.currentData() == "dark"
        self.ctx.dark = dark
        self.recompute_theme()
        if self.on_theme_changed:
            self.on_theme_changed(dark)

    def recompute_theme(self) -> None:
        from app.gui.theme import apply_theme
        from PySide6.QtWidgets import QApplication
        apply_theme(QApplication.instance(), self.ctx.dark)

    def _pick_ffmpeg(self) -> None:
        d = QFileDialog.getExistingDirectory(self, tr("FFmpeg-Binärverzeichnis"))
        if d:
            self.ed_ffmpeg.setText(d)

    def _test_ffmpeg(self) -> None:
        self.ctx.config.ffmpeg_dir = self.ed_ffmpeg.text().strip()
        ok = self.ctx.config.ffmpeg_ok
        self.lbl_ff.setText(tr("✓ gefunden") if ok else tr("✗ nicht gefunden"))

    def _test_ai(self) -> None:
        try:
            from app.ai.client import AiClient
        except ImportError:
            self.lbl_ai.setText(tr("KI-Client fehlt (noch nicht implementiert)"))
            return
        cfg = self.ctx.config.ai
        cfg.update(enabled=True, base_url=self.ed_ai_url.text().strip(),
                   model=self.ed_ai_model.text().strip(),
                   timeout_s=self.sp_ai_to.value(),
                   supports_vision=self.chk_vision.isChecked())
        client = AiClient(cfg)
        ok, msg = client.test_connection()
        self.lbl_ai.setText(("✓ " if ok else "✗ ") + msg[:200])

    def _save(self) -> None:
        c = self.ctx.config
        c.set("workers", self.sp_workers.value())
        c.set("hash_block_mib", self.sp_block.value())
        c.set("batch_size", self.sp_batch.value())
        c.set("identical_max_hamming", self.sp_ident.value())
        c.set("similar_max_hamming", self.sp_sim.value())
        c.set("video_frame_samples", self.sp_frames.value())
        c.set("video_duration_tolerance", self.sp_tol.value())
        c.set("bucket_limit", self.sp_bucket.value())
        c.ffmpeg_dir = self.ed_ffmpeg.text().strip()
        ai = c.ai
        ai.update(enabled=self.chk_ai.isChecked(),
                  base_url=self.ed_ai_url.text().strip(),
                  model=self.ed_ai_model.text().strip(),
                  timeout_s=self.sp_ai_to.value(),
                  supports_vision=self.chk_vision.isChecked())
        c.set("ai", ai)
        c.set("theme", "dark" if self.ctx.dark else "light")
        self.ctx.save_config()
        QMessageBox.information(self, tr("Einstellungen"), tr("Gespeichert."))