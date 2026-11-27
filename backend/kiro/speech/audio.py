"""WAV checks done server-side (the client also measures; we never trust it blindly)."""

from __future__ import annotations

import io
import math
import struct
import wave

MAX_WAV_BYTES = 2_000_000  # ~60 s of 16 kHz PCM16


class AudioError(ValueError):
    pass


def inspect_wav(data: bytes) -> dict:
    if len(data) > MAX_WAV_BYTES:
        raise AudioError("audio too long")
    try:
        with wave.open(io.BytesIO(data)) as w:
            rate, width, channels, frames = w.getframerate(), w.getsampwidth(), w.getnchannels(), w.getnframes()
            pcm = w.readframes(frames)
    except (wave.Error, EOFError) as exc:
        raise AudioError("not a WAV file") from exc
    if width != 2 or channels != 1 or rate not in (8000, 16000, 22050, 24000, 44100, 48000):
        raise AudioError("expected mono 16-bit PCM WAV")
    n = len(pcm) // 2
    if n == 0:
        return {"duration_ms": 0, "rms_db": -100.0}
    samples = struct.unpack(f"<{n}h", pcm[: n * 2])
    rms = math.sqrt(sum(s * s for s in samples) / n) / 32768
    return {"duration_ms": int(1000 * n / rate), "rms_db": round(20 * math.log10(max(rms, 1e-6)), 1)}
