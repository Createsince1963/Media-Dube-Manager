# -*- coding: utf-8 -*-
"""FFmpegFramePlayer: _decode_frame auf synthetischem lavfi-MP4 → Pixmap
nicht leer; Frame-Count plausibel (skipif ohne ffmpeg_dir)."""
from __future__ import annotations

import os
import subprocess

import pytest

from app.viewer.ff_frame_player import (
    _decode_frame, frame_to_pixmap, probe_video, scaled_dims,
)


def _have_ffmpeg() -> bool:
    from app.core.config import _find_ffmpeg
    return bool(_find_ffmpeg())


pytestmark = pytest.mark.skipif(not _have_ffmpeg(),
                                reason="ffmpeg/ffprobe nicht gefunden")


@pytest.fixture()
def synth_mp4(tmp_path):
    """320x240, 25 fps, 2 s → 50 Frames."""
    from app.core.config import _find_ffmpeg
    p = str(tmp_path / "synth.mp4")
    subprocess.run([os.path.join(_find_ffmpeg(), "ffmpeg.exe"),
                    "-hide_banner", "-loglevel", "error",
                    "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25",
                    "-t", "2", "-c:v", "libx264", "-pix_fmt", "yuv420p", p],
                   check=True, timeout=60)
    return p


class TestProbe:
    def test_probe_counts(self, synth_mp4, ffmpeg_dir):
        from app.core.config import AppConfig
        cfg = AppConfig.load("")
        cfg.set("ffmpeg_dir", ffmpeg_dir)
        info = probe_video(synth_mp4, cfg.ffprobe_exe)
        assert info is not None
        assert (info.width, info.height) == (320, 240)
        assert abs(info.fps - 25.0) < 0.5
        assert 45 <= info.frame_count <= 55   # 2 s × 25 fps = 50 (±)

    def test_probe_missing_file(self, tmp_path, ffmpeg_dir):
        from app.core.config import AppConfig
        cfg = AppConfig.load("")
        cfg.set("ffmpeg_dir", ffmpeg_dir)
        assert probe_video(str(tmp_path / "nope.mp4"), cfg.ffprobe_exe) is None


class TestDecodeFrame:
    def test_decode_frame0_pixels(self, synth_mp4, ffmpeg_dir):
        from app.core.config import AppConfig
        cfg = AppConfig.load("")
        cfg.set("ffmpeg_dir", ffmpeg_dir)
        data = _decode_frame(synth_mp4, 0, 25.0, cfg.ffmpeg_exe, 320, 240)
        assert data is not None
        assert len(data) == 320 * 240 * 3
        pm = frame_to_pixmap(data, 320, 240)
        assert not pm.isNull()
        assert (pm.width(), pm.height()) == (320, 240)

    def test_decode_later_frame_differs(self, synth_mp4, ffmpeg_dir):
        from app.core.config import AppConfig
        cfg = AppConfig.load("")
        cfg.set("ffmpeg_dir", ffmpeg_dir)
        d0 = _decode_frame(synth_mp4, 0, 25.0, cfg.ffmpeg_exe, 320, 240)
        d25 = _decode_frame(synth_mp4, 25, 25.0, cfg.ffmpeg_exe, 320, 240)
        assert d0 and d25
        assert d0 != d25   # testsrc2 ändert sich über die Zeit

    def test_decode_scaled(self, synth_mp4, ffmpeg_dir):
        from app.core.config import AppConfig
        cfg = AppConfig.load("")
        cfg.set("ffmpeg_dir", ffmpeg_dir)
        data = _decode_frame(synth_mp4, 5, 25.0, cfg.ffmpeg_exe, 320, 240,
                             scale_px=160)
        assert data is not None
        assert len(data) == 160 * 120 * 3
        pm = frame_to_pixmap(data, 160, 120)
        assert not pm.isNull()

    def test_frame_to_pixmap_short_data(self):
        assert frame_to_pixmap(b"\x00" * 10, 320, 240).isNull()

    def test_scaled_dims(self):
        from app.viewer.ff_frame_player import VideoInfo
        info = VideoInfo(320, 240, 25.0, 2.0, 50)
        assert scaled_dims(info, None) == (320, 240)
        assert scaled_dims(info, 160) == (160, 120)
        assert scaled_dims(info, 640) == (320, 240)   # nicht hochskalieren