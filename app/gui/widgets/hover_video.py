# -*- coding: utf-8 -*-
"""Play a video inside its preview tile while the mouse rests on it (muted)."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QWidget

from app.core import video_cv

HOVER_DELAY_MS = 600
MAX_FPS = 25.0


class HoverVideo(QObject):
    """show(pixmap) displays one frame, restore() brings back the still image."""

    def __init__(self, widget: QWidget, path: str, size, show, restore) -> None:
        super().__init__(widget)
        self.path, self.size_of, self.show, self.restore = path, size, show, restore
        self.capture = None
        self.delay = QTimer(self)
        self.delay.setSingleShot(True)
        self.delay.setInterval(HOVER_DELAY_MS)
        self.delay.timeout.connect(self.start)
        self.tick = QTimer(self)
        self.tick.timeout.connect(self.next_frame)
        widget.installEventFilter(self)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 (Qt)
        kind = event.type()
        if kind == QEvent.Enter:
            self.delay.start()
        elif kind in (QEvent.Leave, QEvent.Hide, QEvent.MouseButtonPress):
            self.stop()
        return False

    def start(self) -> None:
        if not video_cv.available():
            return
        self.capture = video_cv.cv2.VideoCapture(self.path)
        if not self.capture.isOpened():
            self.stop()
            return
        fps = self.capture.get(video_cv.cv2.CAP_PROP_FPS) or MAX_FPS
        self.tick.start(int(1000 / min(fps, MAX_FPS)))

    def next_frame(self) -> None:
        cv2 = video_cv.cv2
        ok, frame = self.capture.read()
        if not ok:                                  # loop
            self.capture.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ok, frame = self.capture.read()
            if not ok:
                self.stop()
                return
        frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        height, width = frame.shape[:2]
        image = QImage(frame.data, width, height, 3 * width, QImage.Format_RGB888)
        self.show(QPixmap.fromImage(image).scaled(
            self.size_of(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def stop(self) -> None:
        self.delay.stop()
        playing = self.capture is not None
        self.tick.stop()
        if playing:
            self.capture.release()                  # unlocks the file on Windows
            self.capture = None
            self.restore()
