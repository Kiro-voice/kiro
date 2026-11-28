"""Small audio helpers. All audio in the pipeline is 16 kHz mono float32."""

import io
import wave

import numpy as np

SAMPLE_RATE = 16000


def with_lead_in(samples: np.ndarray) -> np.ndarray:
    """Adds half a second of silence at the start. Whisper and Sarvam miss the first word without it."""
    return np.concatenate([np.zeros(SAMPLE_RATE // 2, dtype=np.float32), samples])


def to_wav(samples: np.ndarray) -> bytes:
    """float32 samples -> WAV file bytes, for sending to STT services."""
    pcm = (np.clip(samples, -1, 1) * 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()
