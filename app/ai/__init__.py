# -*- coding: utf-8 -*-
"""Optionale KI-Schnittstelle (OpenAI-kompatibel) — nur Bewertung, nie Erkennung."""
from __future__ import annotations

from app.ai.client import AiClient, AiClientError, from_config

__all__ = ["AiClient", "AiClientError", "from_config"]
