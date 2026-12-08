"""Wake word check: does a sentence start with 'kiro'?"""

import platform

import numpy as np

from voice.audio import SAMPLE_RATE, with_lead_in
from voice.config import settings

# Local Whisper (MLX) only runs on Apple Silicon Macs.
try:
    import mlx_whisper
except ImportError:
    mlx_whisper = None


def local_whisper_available() -> bool:
    return mlx_whisper is not None and platform.system() == "Darwin" and platform.machine() == "arm64"


def words_after_greeting(text: str) -> list[str]:
    words = [word for part in text.lower().split() if (word := part.strip(".,:;!?।\"'“”"))]
    while len(words) > 1 and words[0] in {"hey", "hi", "हे", "हेय", "हाय", "हाई"}:
        words = words[1:]
    return words


def find_wake_word(text: str) -> str | None:
    """Match a leading wake word, optionally after hey/hi, including split spellings like 'ki rau'."""
    words = words_after_greeting(text)
    for candidate in words[:1] + ["".join(words[:2])]:
        if candidate in settings["wake_words"]:
            return candidate
    return None


def only_wake_word(text: str) -> bool:
    """True if nothing but the wake word was said ("कीरो", "Kiro, kiro"): the sentence hasn't started yet."""
    words = words_after_greeting(text)
    while words:
        if words[0] in settings["wake_words"]:
            words = words[1:]
        elif "".join(words[:2]) in settings["wake_words"]:
            words = words[2:]
        else:
            break
    return not words


def transcribe_locally(samples: np.ndarray) -> str:
    """Rough transcript of the first few seconds, using Whisper on this Mac's GPU."""
    head = samples[: int(settings["wake_check_seconds"] * SAMPLE_RATE)]
    result = mlx_whisper.transcribe(
        with_lead_in(head),
        path_or_hf_repo=settings["local_whisper_model"],
        language="hi",
    )
    return result["text"].strip()


def warm_up():
    """Loads the Whisper model into memory so the first wake check isn't slow."""
    transcribe_locally(np.zeros(SAMPLE_RATE, dtype=np.float32))
