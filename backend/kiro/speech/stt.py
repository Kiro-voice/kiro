"""Speech-to-text via the Wispr Flow REST API.

Request: 16 kHz mono WAV, base64; the shop's language; product and customer names as the
dictionary; recent turns as conversation context so "haan" / "do" read naturally.
Wispr returns no confidence score: see nlu/quality.py for how Kiro estimates one.
Audio is held in memory only for this call and never stored.
"""

from __future__ import annotations

import base64
import logging
import time
import uuid

import httpx

from ..config import settings
from ..i18n import STT_LANG

log = logging.getLogger("kiro.stt")


class STTError(RuntimeError):
    pass


class WisprSTT:
    def __init__(self) -> None:
        self.enabled = bool(settings.wispr_api_key)
        self._client = httpx.Client(timeout=httpx.Timeout(8.0, connect=3.0)) if self.enabled else None
        self.conversation_id = str(uuid.uuid4())

    def transcribe(self, wav: bytes, lang: str, dictionary: list[str], recent: list[str]) -> tuple[str, float]:
        """Returns (text, latency_seconds)."""
        if not self._client:
            raise STTError("Wispr is not configured (set WISPR_API_KEY)")
        body = {
            "audio": base64.b64encode(wav).decode("ascii"),
            "language": STT_LANG.get(lang, ["hi", "en"]),
            "context": {
                "app": {"name": "Kiro", "type": "other"},
                "dictionary_context": dictionary[:300],
                "conversation": {
                    "id": self.conversation_id,
                    "participants": ["shopkeeper", "Kiro"],
                    "messages": [{"role": "user", "content": r} for r in recent[-4:]],
                },
            },
        }
        started = time.perf_counter()
        try:
            resp = self._client.post(
                settings.wispr_url, json=body, headers={"Authorization": f"Bearer {settings.wispr_api_key}"}
            )
        except httpx.HTTPError as exc:
            raise STTError(f"wispr unreachable: {type(exc).__name__}") from exc
        if resp.status_code >= 400:
            raise STTError(f"wispr error {resp.status_code}")
        text = (resp.json().get("text") or "").strip()
        return text, time.perf_counter() - started
