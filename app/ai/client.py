# -*- coding: utf-8 -*-
"""AiClient — OpenAI-kompatible KI-Schnittstelle (requests, synchron).

Einsatz (Architektur §8): ausschließlich Bewertung/Vorschlag —
Gruppen-Bewertung ("Welche Datei ist das Original?") und Verbindungstest.
NIE im Erkennungspfad; die Erkennung bleibt deterministisch. Der Antworttext
landet als ai_rationale in duplicate_groups.

Settings-Dict (aus config/app.json "ai"-Block bzw. application_settings):
    enabled, base_url, model, timeout_s, supports_vision

Vision: Bilder werden als base64-data-URI in ein Content-Array gestellt —
NUR wenn supports_vision. Sonst Text-Fallback: Pfade + Metadaten als Text.
"""
from __future__ import annotations

import base64
import os

import requests

from app.core.config import AppConfig
from app.core.models import MediaFile
from app.core.i18n import tr

DEFAULT_TIMEOUT_S = 60.0
MAX_IMAGE_BYTES = 8 * 1024 * 1024   # Data-URI-Cap (Riesendaten vermeiden)

_MIME_BY_EXT = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
    ".gif": "image/gif", ".webp": "image/webp", ".bmp": "image/bmp",
    ".tif": "image/tiff", ".tiff": "image/tiff",
}


class AiClientError(RuntimeError):
    """Saubere Fehlerstrings für Transport-/Antwortprobleme."""


def from_config(config: AppConfig) -> "AiClient":
    """Client aus dem AppConfig-ai-Block bauen."""
    return AiClient(dict(config.ai))


class AiClient:
    """Synchroner OpenAI-kompatibler Client (Basalt/Strata oder beliebiger)."""

    def __init__(self, settings: dict) -> None:
        s = dict(settings or {})
        self._enabled = bool(s.get("enabled", False))
        self._base_url = str(s.get("base_url") or "").rstrip("/")
        self._model = str(s.get("model") or "")
        try:
            self._timeout = float(s.get("timeout_s", DEFAULT_TIMEOUT_S) or DEFAULT_TIMEOUT_S)
        except (TypeError, ValueError):
            self._timeout = DEFAULT_TIMEOUT_S
        self._vision = bool(s.get("supports_vision", True))

    # ------------------------------------------------------------ Eigenschaften
    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def base_url(self) -> str:
        return self._base_url

    @property
    def model(self) -> str:
        return self._model

    @property
    def timeout_s(self) -> float:
        return self._timeout

    @property
    def supports_vision(self) -> bool:
        return self._vision

    def _api_url(self, path: str) -> str:
        """"/v1" normalisiert anhängen: http://h:8080 → http://h:8080/v1…"""
        base = self._base_url
        if not base:
            raise AiClientError("Kein base_url konfiguriert (ai.base_url).")
        if not base.endswith("/v1"):
            base += "/v1"
        return base + path

    # ------------------------------------------------------------ Kern: chat
    def chat(self, messages: list[dict],
             images: list[str] | None = None) -> str:
        """POST /v1/chat/completions → Antworttext.

        messages: [{"role": …, "content": "…"}, …].
        images: Dateipfade; bei supports_vision als data-URI-Array an die
        letzte User-Message gehängt, sonst Text-Fallback (Pfade+Metadaten).
        """
        if not messages:
            raise AiClientError("chat(): leere messages.")
        msgs = [dict(m) for m in messages]
        if images:
            last = msgs[-1]
            text = str(last.get("content") or "")
            if self._vision:
                parts: list[dict] = []
                if text:
                    parts.append({"type": "text", "text": text})
                for p in images:
                    uri = self._data_uri(p)
                    if uri:
                        parts.append({"type": "image_url",
                                      "image_url": {"url": uri}})
                if len(parts) > 1 or (parts and not text):
                    last["content"] = parts
                elif text:
                    last["content"] = text + "\n" + self._image_text_block(images)
            else:
                last["content"] = (text + "\n" + self._image_text_block(images)).strip()

        payload = {"model": self._model, "messages": msgs}
        data = self._post("/chat/completions", payload)
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise AiClientError(
                f"Unerwartete Antwort: {str(data)[:300]}") from exc
        if isinstance(content, list):   # manche Server: content-Blöcke
            content = "".join(
                b.get("text", "") for b in content if isinstance(b, dict))
        return str(content or "")

    # ------------------------------------------------------------ rate_group
    def rate_group(self, group_files: list[MediaFile]) -> str:
        """Bewertungsprompt für eine Dubletten-Gruppe → Antworttext.

        Bei supports_vision werden Bild-Dateien (≤ MAX_IMAGE_BYTES) zusätzlich
        als Data-URI angehängt; Videos liefern immer nur Metadaten.
        Der Text ist der Candidate für duplicate_groups.ai_rationale.
        """
        if not group_files:
            raise AiClientError("rate_group(): leere Gruppe.")
        lines = []
        image_paths: list[str] = []
        for i, mf in enumerate(group_files, 1):
            dim = f"{mf.width}x{mf.height}" if mf.width and mf.height else "?"
            lines.append(
                f"{i}. {mf.full_path or mf.rel_path} — Typ: {mf.kind.value}, "
                f"Auflösung: {dim}, Größe: {mf.size / (1024 * 1024):.2f} MiB, "
                f"Dauer: {mf.duration_s:.1f} s")
            if mf.kind.value == "image" and mf.full_path:
                try:
                    if os.path.isfile(mf.full_path) and \
                            os.path.getsize(mf.full_path) <= MAX_IMAGE_BYTES:
                        image_paths.append(mf.full_path)
                except OSError:
                    pass
        prompt = (
            "Du bewertest eine Dubletten-Gruppe (Media Duplicate Manager).\n"
            "Folgende Dateien zeigen/nennen denselben Inhalt:\n\n"
            + "\n".join(lines)
            + "\n\nWelche Datei ist das Original? "
            "Begründe kurz (1–3 Sätze, nenne die Datei-Nummer).")
        return self.chat(
            [{"role": "system",
              "content": "Du bist ein Dubletten-Gutachter für eine lokale "
                         "Fotobibliothek. Antworte knapp und konkret."},
             {"role": "user", "content": prompt}],
            images=image_paths or None)

    # ------------------------------------------------------------ Verbindung
    def test_connection(self) -> tuple[bool, str]:
        """GET /v1/models → (ok, Meldung). Timeout/Fehler werden zu Strings."""
        if not self._base_url:
            return False, "Kein base_url konfiguriert (ai.base_url)."
        url = self._api_url("/models")
        try:
            resp = requests.get(url, timeout=self._timeout)
        except requests.Timeout:
            return False, tr('Timeout nach {:g} s ({}).').format(self._timeout, url)
        except requests.RequestException as exc:
            return False, tr('Nicht erreichbar: {} — {}').format(url, exc)
        if resp.status_code >= 400:
            return False, tr('HTTP {} bei {}.').format(resp.status_code, url)
        try:
            data = resp.json()
            n = len(data.get("data") or [])
        except ValueError:
            return True, tr("Server erreichbar (Antwort kein JSON — ok für Test).")
        return True, tr('Server erreichbar — {} Modell(e) gemeldet.').format(n)

    # ------------------------------------------------------------ intern
    def _post(self, path: str, payload: dict) -> dict:
        url = self._api_url(path)
        try:
            resp = requests.post(url, json=payload, timeout=self._timeout)
        except requests.Timeout as exc:
            raise AiClientError(
                tr('Timeout nach {:g} s ({}).').format(self._timeout, url)) from exc
        except requests.RequestException as exc:
            raise AiClientError(tr('Anfrage fehlgeschlagen: {} — {}').format(url, exc)) from exc
        if resp.status_code >= 400:
            raise AiClientError(
                tr('HTTP {} bei {}: {}').format(resp.status_code, url, resp.text[:300]))
        try:
            return resp.json()
        except ValueError as exc:
            raise AiClientError(
                tr('Antwort kein JSON: {}').format(resp.text[:300])) from exc

    @staticmethod
    def _data_uri(path: str) -> str | None:
        """Datei → data-URI (None wenn fehlend/zu groß/unbekannter Typ)."""
        if not path or not os.path.isfile(path):
            return None
        ext = os.path.splitext(path)[1].lower()
        mime = _MIME_BY_EXT.get(ext)
        if not mime:
            return None
        try:
            if os.path.getsize(path) > MAX_IMAGE_BYTES:
                return None
            with open(path, "rb") as f:
                blob = f.read()
        except OSError:
            return None
        return f"data:{mime};base64,{base64.b64encode(blob).decode('ascii')}"

    @staticmethod
    def _image_text_block(paths: list[str]) -> str:
        """Text-Fallback ohne Vision: Pfade + Metadaten als Text."""
        out = ["[Bezigte Bilddateien]"]
        for p in paths:
            info = ""
            try:
                if os.path.isfile(p):
                    size = os.path.getsize(p)
                    dim = _pillow_dims(p)
                    info = f" ({size / (1024 * 1024):.2f} MiB, {dim or '?'} px)"
            except OSError:
                pass
            out.append(f"- {p}{info}")
        return "\n".join(out)


def _pillow_dims(path: str) -> str | None:
    try:
        from PIL import Image
        with Image.open(path) as im:
            return f"{im.width}x{im.height}"
    except Exception:
        return None