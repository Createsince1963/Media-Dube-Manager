# -*- coding: utf-8 -*-
"""ImageView offscreen: set_image → Pixmap; Sync-Gruppe: Zoom propagiert,
kein Zirkel (source-Flag), Pan propagiert."""
from __future__ import annotations

import os

import pytest
from PIL import Image

from app.viewer.image_view import FitMode, ImageView, ImageViewSync, load_pixmap


@pytest.fixture()
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def img_file(tmp_path):
    p = str(tmp_path / "pic.png")
    Image.new("RGB", (800, 600), (200, 30, 30)).save(p)
    return p


class TestLoadPixmap:
    def test_load(self, img_file):
        pm = load_pixmap(img_file)
        assert not pm.isNull()
        assert (pm.width(), pm.height()) == (800, 600)

    def test_load_max_px_hint(self, img_file):
        pm = load_pixmap(img_file, max_px=100)
        assert not pm.isNull()
        assert max(pm.width(), pm.height()) <= 100

    def test_missing_file(self, tmp_path):
        assert load_pixmap(str(tmp_path / "x.png")).isNull()


class TestImageView:
    def test_set_image_sets_pixmap(self, qapp, img_file):
        view = ImageView()
        view.resize(400, 300)
        view.set_image(img_file)
        assert not view.pixmap.isNull()
        assert view.scene().items()
        item = view.scene().items()[0]
        assert not item.pixmap().isNull()
        assert view.fit_mode is FitMode.FIT

    def test_fit_modes(self, qapp, img_file):
        view = ImageView()
        view.resize(400, 300)
        view.set_image(img_file)
        view.set_fit_mode(FitMode.ACTUAL)
        assert abs(view.current_scale() - 1.0) < 1e-6
        view.set_fit_mode(FitMode.CUSTOM)
        view.set_custom_scale(2.0)
        assert abs(view.current_scale() - 2.0) < 1e-6
        # Zurück auf FIT → again einpassen (Faktor < 1 bei 800x600 in 400x300)
        view.set_fit_mode(FitMode.FIT)
        assert view.current_scale() < 1.0

    def test_pan_propagates(self, qapp, img_file):
        from PySide6.QtCore import QPointF
        a, b = ImageView(), ImageView()
        for v in (a, b):
            v.set_image(img_file)
        group = ImageViewSync()
        group.add(a)
        group.add(b)
        a.pan_by(10.0, 5.0)
        pa = a.transform().map(QPointF(0, 0))
        pb = b.transform().map(QPointF(0, 0))
        assert abs(pb.x() - pa.x()) < 1e-6
        assert abs(pb.y() - pa.y()) < 1e-6

    def test_zoom_by_clamped(self, qapp, img_file):
        view = ImageView()
        view.set_image(img_file)
        for _ in range(50):
            view.zoom_by(2.0)
        assert view.current_scale() <= 16.0 + 1e-9
        for _ in range(80):
            view.zoom_by(0.3)
        assert view.current_scale() >= 0.05 - 1e-9


class TestSync:
    def test_zoom_propagates_no_loop(self, qapp, img_file):
        a, b = ImageView(), ImageView()
        for v in (a, b):
            v.set_image(img_file)
            v.set_fit_mode(FitMode.ACTUAL)   # Baseline exakt 1.0
        group = ImageViewSync()
        group.add(a)
        group.add(b)
        a.zoom_by(2.0)
        # B muss denselben Faktor haben — nicht das Doppelte (kein Zirkel):
        assert abs(b.current_scale() - a.current_scale()) < 1e-6
        assert abs(b.current_scale() - 2.0) < 1e-6
        assert abs(a.current_scale() - 2.0) < 1e-6

    def test_four_panels(self, qapp, img_file):
        views = [ImageView() for _ in range(4)]
        for v in views:
            v.set_image(img_file)
        group = ImageViewSync()
        for v in views:
            group.add(v)
        group.zoom_to(3.0)
        for v in views:
            assert abs(v.current_scale() - 3.0) < 1e-6
        # Geste in Panel 2 → alle anderen folgen
        views[2].zoom_by(2.0)   # 3.0 → 6.0, Geste propagiert
        for v in views:
            assert abs(v.current_scale() - 6.0) < 1e-6

    def test_remove_stops_propagation(self, qapp, img_file):
        a, b = ImageView(), ImageView()
        for v in (a, b):
            v.set_image(img_file)
            v.set_fit_mode(FitMode.ACTUAL)   # Baseline exakt 1.0
        group = ImageViewSync()
        group.add(a)
        group.add(b)
        group.remove(b)
        a.zoom_by(2.0)
        assert abs(a.current_scale() - 2.0) < 1e-6
        assert abs(b.current_scale() - 1.0) < 1e-6