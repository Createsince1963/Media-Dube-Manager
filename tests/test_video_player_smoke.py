# -*- coding: utf-8 -*-
"""VideoPlayer offscreen-Smoke: baut mit synthetischem Video, Transport-
Signale (keine echte Ausgabe nötig), Backend-Wahl .mts → ffmpeg."""
from __future__ import annotations

import os
import subprocess

import pytest

from app.core.config import AppConfig, _find_ffmpeg
from app.viewer.video_player import VideoBackend, VideoPlayer

pytestmark = pytest.mark.skipif(not _find_ffmpeg(),
                                reason="ffmpeg/ffprobe nicht gefunden")


@pytest.fixture()
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def synth_mp4(tmp_path):
    p = str(tmp_path / "synth.mp4")
    subprocess.run([os.path.join(_find_ffmpeg(), "ffmpeg.exe"),
                    "-hide_banner", "-loglevel", "error",
                    "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25",
                    "-t", "1", "-c:v", "libx264", "-pix_fmt", "yuv420p", p],
                   check=True, timeout=60)
    return p


@pytest.fixture()
def config(ffmpeg_dir):
    cfg = AppConfig.load("")
    if ffmpeg_dir:
        cfg.set("ffmpeg_dir", ffmpeg_dir)
    return cfg


class TestSmoke:
    def test_build_and_open(self, qapp, config, synth_mp4):
        player = VideoPlayer(config)
        player.resize(480, 360)
        backend = player.open(synth_mp4)
        assert backend is VideoBackend.QT
        assert player.backend is VideoBackend.QT
        assert player.path == synth_mp4

    def test_play_pause_toggle_signals(self, qapp, config, synth_mp4):
        from PySide6.QtMultimedia import QMediaPlayer
        from PySide6.QtTest import QSignalSpy
        player = VideoPlayer(config)
        player.open(synth_mp4)
        spy = QSignalSpy(player.playing_changed)
        player.play()
        # QT-Backend: Abspielstart ist asynchron (load → PlayingState).
        # Offscreen evtl. ohne Media-Backend → Toleranz: Spy ODER State.
        deadline = 3.0
        import time
        t0 = time.time()
        while (spy.count() < 1 and not player.is_playing
               and time.time() - t0 < deadline):
            qapp.processEvents()
            time.sleep(0.02)
        assert spy.count() >= 1 or player.is_playing or \
            player._media.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        player.pause()
        player.toggle_playback()   # kein Crash, Zustand konsistent

    def test_frame_step_signal(self, qapp, config, synth_mp4):
        player = VideoPlayer(config)
        player.open(synth_mp4)
        seen: list[int] = []
        player.frame_step.connect(seen.append)
        player.step_frame(+1)
        player.step_frame(-1)
        assert seen == [1, -1]

    def test_mts_backend_choice(self, qapp, config, tmp_path):
        """.mts nur mit ffmpeg_ok → FFMPEG-Backend."""
        fake = str(tmp_path / "clip.mts")
        open(fake, "wb").write(b"\x00" * 64)
        player = VideoPlayer(config)
        backend = player.open(fake)
        assert backend is VideoBackend.FFMPEG
        assert player.backend is VideoBackend.FFMPEG

    def test_ffmpeg_backend_frames(self, qapp, config, synth_mp4, tmp_path):
        """Erzwungener ffmpeg-Backend-Pfad: Frames dekodierbar."""
        from PySide6.QtTest import QSignalSpy
        player = VideoPlayer(config)
        backend = player.open(synth_mp4, force_ffmpeg=True)
        assert backend is VideoBackend.FFMPEG
        ff = player._ff_player
        assert ff is not None
        assert ff.frame_count >= 20
        spy = QSignalSpy(ff.frame_pixmap)
        ff.seek_frame(5)
        # Decode-Thread abwarten (max. 5 s)
        deadline = 5.0
        import time
        t0 = time.time()
        while spy.count() < 1 and time.time() - t0 < deadline:
            qapp.processEvents()
            time.sleep(0.02)
        assert spy.count() >= 1
        pixmap = spy.at(0)[0]
        assert not pixmap.isNull()