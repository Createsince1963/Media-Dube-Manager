# -*- coding: utf-8 -*-
"""Bild-Panel: QGraphicsView mit Fit-Modi, Rad-Zoom und optionaler
Synchrongruppe (2/4 Panels nebeneinander).

Sync-Design (Zirkularschutz):
- Jede View besitzt optional eine Referenz auf ihre ImageViewSync-Gruppe.
- Nutzer-Geste (zoom_by/pan_by) setzt den Transform der eigenen View und
  emittiert DANN zoomed(scale, self) / panned(dx, dy, self).
- Die Gruppe empfängt das Signal und wendet dasselbe auf alle ANDEREN Views
  an (apply_scale/pan_delta ohne erneutes Emitteren) — `source` ist der
  Zirkularschutz, kein separates Signal-Blocking nötig.
"""
from __future__ import annotations

import enum

from PySide6.QtCore import QObject, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QImageReader, QPainter, QPixmap, QTransform
from PySide6.QtWidgets import QGraphicsPixmapItem, QGraphicsScene, QGraphicsView

ZOOM_MIN = 0.05
ZOOM_MAX = 16.0


class FitMode(enum.Enum):
    """Ansichts-Modus des Bild-Panels."""
    FIT = "fit"          # einpassen in den Viewport
    ACTUAL = "actual"    # 100 % (1 Bildpunkt = 1 Pixel)
    CUSTOM = "custom"    # frei gewählter Faktor (set_custom_scale)


def load_pixmap(path: str, max_px: int | None = None) -> QPixmap:
    """Bild von Platte als QPixmap (QImageReader, ohne volle Decodierung wenn
    möglich). max_px = Größen-Hinweis für den Decoder (Seitenverhältnis bleibt
    erhalten, längste Seite ≤ max_px). Leeres QPixmap bei Fehler."""
    reader = QImageReader(path)
    reader.setAutoTransform(True)          # honour EXIF orientation
    if max_px and max_px > 0:
        size = reader.size()
        if size.isValid() and max(size.width(), size.height()) > max_px:
            w, h = size.width(), size.height()
            if w >= h:
                tw, th = max_px, max(1, round(h * max_px / w))
            else:
                tw, th = max(1, round(w * max_px / h)), max_px
            reader.setScaledSize(QSize(tw, th))
    image = reader.read()
    if image.isNull():
        return QPixmap()
    return QPixmap.fromImage(image)


class ImageView(QGraphicsView):
    """Ein Bild-Panel. Zoom per Mausrad (Strg = fein), Pan per Ziehen."""
    zoomed = Signal(float, object)   # (neuer Faktor, auslösende View)
    panned = Signal(float, float, object)  # (dx, dy, auslösende View)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self._pix_item = QGraphicsPixmapItem()
        self._pix_item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self._scene.addItem(self._pix_item)
        self.setRenderHint(self.renderHints() | QPainter.RenderHint.Antialiasing)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self._pixmap = QPixmap()
        self._fit_mode = FitMode.FIT
        self._custom_scale = 1.0
        self._sync: ImageViewSync | None = None

    # ------------------------------------------------------------ Bild/Image
    def set_image(self, path: str, max_px: int | None = None) -> None:
        """Bild laden und according zum Fit-Modus anzeigen."""
        self._pixmap = load_pixmap(path, max_px)
        self._pix_item.setPixmap(self._pixmap)
        rect = QRectF(self._pixmap.rect()) if not self._pixmap.isNull() else QRectF()
        self._scene.setSceneRect(rect)
        self.apply_fit()

    @property
    def pixmap(self) -> QPixmap:
        return self._pixmap

    @property
    def fit_mode(self) -> FitMode:
        return self._fit_mode

    def set_fit_mode(self, mode: FitMode) -> None:
        self._fit_mode = mode
        self.apply_fit()

    def set_custom_scale(self, scale: float) -> None:
        """Faktor für FitMode.CUSTOM setzen (und bei aktivem CUSTOM anwenden)."""
        self._custom_scale = max(ZOOM_MIN, min(ZOOM_MAX, float(scale)))
        if self._fit_mode is FitMode.CUSTOM:
            self.apply_fit()

    def apply_fit(self) -> None:
        """Transform gemäß Fit-Modus neu anwenden (auch bei Resize nötig)."""
        if self._pixmap.isNull():
            self.resetTransform()
            return
        if self._fit_mode is FitMode.FIT:
            self.resetTransform()
            self.fitInView(self._pix_item, Qt.AspectRatioMode.KeepAspectRatio)
        elif self._fit_mode is FitMode.ACTUAL:
            self.resetTransform()
            self.scale(1.0, 1.0)
        else:  # CUSTOM
            self.resetTransform()
            self.scale(self._custom_scale, self._custom_scale)

    def resizeEvent(self, event) -> None:  # noqa: N802 (Qt-Konvention)
        super().resizeEvent(event)
        if self._fit_mode is FitMode.FIT and not self._pixmap.isNull():
            self.fitInView(self._pix_item, Qt.AspectRatioMode.KeepAspectRatio)

    # ------------------------------------------------------------ Zoom/Pan
    def current_scale(self) -> float:
        return float(self.transform().m11())

    def apply_scale(self, scale: float) -> None:
        """Absoluten Zoom-Faktor setzen (emittiert NICHT — Aufrufer entscheidet).
        Der Modus wechselt auf CUSTOM, damit ein späteres resizeEvent (nur bei
        FIT aktiv) den Zoom-Faktor nicht überschreibt."""
        scale = max(ZOOM_MIN, min(ZOOM_MAX, float(scale)))
        self._custom_scale = scale
        self._fit_mode = FitMode.CUSTOM
        self.resetTransform()
        self.scale(scale, scale)

    def zoom_by(self, factor: float) -> None:
        """Relativen Zoom (Nutzer-Geste) — propagiert über die Sync-Gruppe."""
        new = self.current_scale() * float(factor)
        self.apply_scale(new)
        self.zoomed.emit(self.current_scale(), self)

    def pan_by(self, dx: float, dy: float) -> None:
        """Relative Pan (Nutzer-Geste) — propagiert über die Sync-Gruppe."""
        t = QTransform(self.transform())
        t.translate(dx, dy)
        self.setTransform(t)
        self.panned.emit(dx, dy, self)

    def apply_pan_delta(self, dx: float, dy: float) -> None:
        """Pan-Delta.apply ohne Emission (Sync-Empfänger)."""
        t = QTransform(self.transform())
        t.translate(dx, dy)
        self.setTransform(t)

    # ------------------------------------------------------------ Events
    def wheelEvent(self, event) -> None:  # noqa: N802
        delta = event.angleDelta().y()
        if delta == 0:
            return
        steps = delta / 120.0
        factor = 1.25 ** steps if (event.modifiers() & Qt.KeyboardModifier.ControlModifier) \
            else 1.25 ** (steps * 1.5)
        self.zoom_by(factor)
        event.accept()

    # ------------------------------------------------------------ Sync
    @property
    def sync_group(self) -> "ImageViewSync | None":
        return self._sync

    def set_sync_group(self, group: "ImageViewSync | None") -> None:
        self._sync = group


class ImageViewSync(QObject):
    """Synchrongruppe für 2–4 Bild-Panels: geteilter Zoom und Pan.

    Nutzung:
        group = ImageViewSync()
        group.add(view_a); group.add(view_b)
        group.zoom_to(2.5)            # alle Panels
        # Geste in Panel A → A emittiert zoomed(s, A) → Gruppe → B, C, D
    """

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._views: list[ImageView] = []

    def add(self, view: ImageView) -> None:
        if view in self._views:
            return
        self._views.append(view)
        view.set_sync_group(self)
        view.zoomed.connect(self._on_view_zoomed)
        view.panned.connect(self._on_view_panned)

    def remove(self, view: ImageView) -> None:
        if view not in self._views:
            return
        try:
            view.zoomed.disconnect(self._on_view_zoomed)
            view.panned.disconnect(self._on_view_panned)
        except (RuntimeError, TypeError):
            pass
        view.set_sync_group(None)
        self._views.remove(view)

    @property
    def views(self) -> list[ImageView]:
        return list(self._views)

    # ------------------------------------------------------- Empfänger
    def _on_view_zoomed(self, scale: float, source: object) -> None:
        self.zoom_to(scale, source)

    def _on_view_panned(self, dx: float, dy: float, source: object) -> None:
        self.pan(dx, dy, source)

    # ------------------------------------------------------- API
    def zoom_to(self, scale: float, source: object = None) -> None:
        """Allen Views außer `source` denselben absoluten Zoom-Faktor aufprägen."""
        for v in self._views:
            if v is source:
                continue
            v.apply_scale(scale)

    def pan(self, dx: float, dy: float, source: object = None) -> None:
        """Dasselbe Pan-Delta auf alle Views außer `source` anwenden."""
        for v in self._views:
            if v is source:
                continue
            v.apply_pan_delta(dx, dy)