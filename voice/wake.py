"""Wake word check: does a sentence mention 'kiro'?"""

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


# Words that can come with the wake word without starting a request: "अच्छा कीरो" still waits for the request.
FILLERS = {"hey", "hi", "हे", "हेय", "हाय", "हाई", "अच्छा", "acha", "achha", "अरे", "arre", "are", "सुनो", "suno",
           "ok", "okay", "ओके", "हाँ", "हां", "haan", "जी", "ji"}


def words(text: str) -> list[str]:
    return [word for part in text.lower().split() if (word := part.strip(".,:;!?।\"'“”"))]


def find_wake_word(text: str) -> str | None:
    """The wake word anywhere in the sentence ("अच्छा कीरो, ये बताना"), including split spellings like 'ki rau'."""
    said = words(text)
    for index in range(len(said)):
        for candidate in (said[index], "".join(said[index:index + 2])):
            if candidate in settings["wake_words"]:
                return candidate
    return None


def only_wake_word(text: str) -> bool:
    """True if nothing but the wake word and fillers was said ("अच्छा कीरो", "Kiro, kiro"): the request hasn't started yet."""
    said, rest = words(text), []
    found = False
    while said:
        if said[0] in settings["wake_words"]:
            said, found = said[1:], True
        elif "".join(said[:2]) in settings["wake_words"]:
            said, found = said[2:], True
        else:
            rest.append(said.pop(0))
    return found and all(word in FILLERS for word in rest)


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
