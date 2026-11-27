"""Text-to-speech with an Indian voice (Sarvam Bulbul). Replies are short and repetitive
("Ho gaya.", "Sahi?"), so synthesised audio is cached in memory to stay inside the 1.5 s
reply budget. Without a key the endpoint returns 204 and the browser speaks instead."""

from __future__ import annotations

import base64
import logging
from collections import OrderedDict

import httpx

from ..config import settings
from ..i18n import TTS_LANG

log = logging.getLogger("kiro.tts")


class SarvamTTS:
    def __init__(self, cache_size: int = 256) -> None:
        self.enabled = bool(settings.sarvam_api_key)
        self._client = httpx.Client(timeout=httpx.Timeout(5.0, connect=2.0)) if self.enabled else None
        self._cache: OrderedDict[tuple[str, str], bytes] = OrderedDict()
        self._size = cache_size

    def synth(self, text: str, lang: str) -> bytes | None:
        if not self._client or not text.strip():
            return None
        key = (lang, text)
        if key in self._cache:
            self._cache.move_to_end(key)
            return self._cache[key]
        body = {
            "text": text[:500],
            "target_language_code": TTS_LANG.get(lang, "hi-IN"),
            "model": settings.sarvam_model,
            "speaker": settings.sarvam_speaker,
        }
        try:
            resp = self._client.post(settings.sarvam_tts_url, json=body, headers={"api-subscription-key": settings.sarvam_api_key or ""})
            resp.raise_for_status()
            audios = resp.json().get("audios") or []
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("tts failed: %s", type(exc).__name__)
            return None
        if not audios:
            return None
        audio = base64.b64decode(audios[0])
        self._cache[key] = audio
        if len(self._cache) > self._size:
            self._cache.popitem(last=False)
        return audio
