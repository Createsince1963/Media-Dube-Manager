# -*- coding: utf-8 -*-
"""AiClient gegen lokalen Mock-Server (http.server im Thread, fixe JSON-
Antwort): chat, rate_group (Text-Fallback ohne Vision), test_connection ok
+ Fehlerpfad (Server down)."""
from __future__ import annotations

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PIL import Image

from app.ai.client import AiClient, AiClientError, from_config
from app.core.models import MediaFile, MediaKind


class _MockHandler(BaseHTTPRequestHandler):
    """Fixe OpenAI-Antwort; merkt den letzten Request-Body."""
    last_body: dict = {}
    last_path: str = ""

    def log_message(self, *args):   # Ruhe
        pass

    def do_GET(self):
        _MockHandler.last_path = self.path
        if self.path.endswith("/v1/models"):
            payload = {"object": "list",
                       "data": [{"id": "mock-model", "object": "model"}]}
            self._send(200, payload)
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        _MockHandler.last_path = self.path
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            _MockHandler.last_body = json.loads(raw)
        except json.JSONDecodeError:
            _MockHandler.last_body = {}
        self._send(200, {"choices": [{"message": {"role": "assistant",
                                                  "content": "Mock-Antwort."}}]})

    def _send(self, code, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class _MockServer:
    def __init__(self):
        _MockHandler.last_body = {}
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _MockHandler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever,
                                       daemon=True)
        self.thread.start()

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)

    @property
    def base_url(self):
        return f"http://127.0.0.1:{self.port}"


def _settings(server: _MockServer | None, **over) -> dict:
    s = {"enabled": True,
         "base_url": server.base_url if server else "http://127.0.0.1:1",
         "model": "mock-model", "timeout_s": 5, "supports_vision": True}
    s.update(over)
    return s


class TestChat:
    def test_chat_text(self):
        srv = _MockServer()
        try:
            client = AiClient(_settings(srv))
            out = client.chat([{"role": "user", "content": "Hallo"}])
            assert out == "Mock-Antwort."
            assert _MockHandler.last_path == "/v1/chat/completions"
            assert _MockHandler.last_body["model"] == "mock-model"
        finally:
            srv.stop()

    def test_base_url_with_v1_suffix(self):
        srv = _MockServer()
        try:
            client = AiClient(_settings(srv))
            client.base_url  # Doku-Zugriff
            c2 = AiClient(_settings(srv, base_url=srv.base_url + "/v1"))
            assert c2.chat([{"role": "user", "content": "x"}]) == "Mock-Antwort."
            assert _MockHandler.last_path == "/v1/chat/completions"
        finally:
            srv.stop()

    def test_chat_with_images_vision(self, tmp_path):
        srv = _MockServer()
        try:
            img = str(tmp_path / "pic.png")
            Image.new("RGB", (64, 48), "blue").save(img)
            client = AiClient(_settings(srv, supports_vision=True))
            out = client.chat([{"role": "user", "content": "Beschreibe"}],
                              images=[img])
            assert out == "Mock-Antwort."
            content = _MockHandler.last_body["messages"][-1]["content"]
            assert isinstance(content, list)
            kinds = [p["type"] for p in content]
            assert "text" in kinds and "image_url" in kinds
            uri = next(p["image_url"]["url"] for p in content
                       if p["type"] == "image_url")
            assert uri.startswith("data:image/png;base64,")
        finally:
            srv.stop()

    def test_chat_text_fallback_without_vision(self, tmp_path):
        srv = _MockServer()
        try:
            img = str(tmp_path / "pic.png")
            Image.new("RGB", (64, 48), "blue").save(img)
            client = AiClient(_settings(srv, supports_vision=False))
            client.chat([{"role": "user", "content": "Beschreibe"}],
                        images=[img])
            content = _MockHandler.last_body["messages"][-1]["content"]
            assert isinstance(content, str)
            assert "pic.png" in content      # Pfade als Text-Fallback
            assert "data:image" not in content
        finally:
            srv.stop()

    def test_chat_error_no_server(self):
        client = AiClient(_settings(None))   # Port 1 → zu
        try:
            client.chat([{"role": "user", "content": "x"}])
            assert False, "sollte AiClientError werfen"
        except AiClientError as exc:
            assert "fehlgeschlagen" in str(exc) or "erreichbar" in str(exc) \
                or "Error" in str(exc)


class TestRateGroup:
    def test_rate_group_text_fallback(self, tmp_path):
        srv = _MockServer()
        try:
            img = str(tmp_path / "a.jpg")
            Image.new("RGB", (640, 480), "red").save(img, "JPEG")
            files = [
                MediaFile(id=1, source_id=1, rel_path="a.jpg",
                          full_path=img, kind=MediaKind.IMAGE,
                          size=os.path.getsize(img), mtime=0.0,
                          width=640, height=480),
                MediaFile(id=2, source_id=2, rel_path="b.jpg",
                          full_path=str(tmp_path / "b.jpg"),
                          kind=MediaKind.IMAGE, size=1234, mtime=0.0,
                          width=640, height=480),
            ]
            client = AiClient(_settings(srv, supports_vision=False))
            out = client.rate_group(files)
            assert out == "Mock-Antwort."
            body = _MockHandler.last_body
            text = body["messages"][-1]["content"]
            assert "Original" in text
            assert "a.jpg" in text and "b.jpg" in text
            assert "640x480" in text
        finally:
            srv.stop()

    def test_rate_group_vision_attaches_images(self, tmp_path):
        srv = _MockServer()
        try:
            img = str(tmp_path / "a.jpg")
            Image.new("RGB", (640, 480), "red").save(img, "JPEG")
            files = [MediaFile(id=1, source_id=1, rel_path="a.jpg",
                               full_path=img, kind=MediaKind.IMAGE,
                               size=os.path.getsize(img), mtime=0.0,
                               width=640, height=480)]
            client = AiClient(_settings(srv, supports_vision=True))
            out = client.rate_group(files)
            assert out == "Mock-Antwort."
            content = _MockHandler.last_body["messages"][-1]["content"]
            assert isinstance(content, list)
            assert any(p["type"] == "image_url" for p in content)
        finally:
            srv.stop()

    def test_rate_group_empty(self):
        client = AiClient(_settings(None))
        try:
            client.rate_group([])
            assert False
        except AiClientError:
            pass


class TestConnection:
    def test_ok(self):
        srv = _MockServer()
        try:
            client = AiClient(_settings(srv))
            ok, msg = client.test_connection()
            assert ok is True
            assert "erreichbar" in msg
            assert _MockHandler.last_path == "/v1/models"
        finally:
            srv.stop()

    def test_server_down(self):
        client = AiClient(_settings(None))   # Port 1, niemand lauscht
        ok, msg = client.test_connection()
        assert ok is False
        assert msg   # sauberer Fehlerstring

    def test_no_base_url(self):
        client = AiClient({"base_url": "", "model": "m"})
        ok, msg = client.test_connection()
        assert ok is False
        assert "base_url" in msg


class TestFromConfig:
    def test_from_config(self, paths):
        from app.core.config import AppConfig
        cfg = AppConfig.load(paths.app_config)
        cfg.set("ai", {"enabled": True, "base_url": "http://x:9",
                       "model": "m2", "timeout_s": 7, "supports_vision": False})
        client = from_config(cfg)
        assert client.enabled and client.model == "m2"
        assert client.timeout_s == 7.0
        assert client.supports_vision is False
        assert client.base_url == "http://x:9"