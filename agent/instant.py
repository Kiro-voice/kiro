"""Instant replies: short fixed phrases kiro says while the agent works (a tool call, or a slow answer).

Their audio is made once at startup and kept in memory, so they play with no wait.
"""

import random
from concurrent.futures import ThreadPoolExecutor

from voice.config import settings
from voice.tts import text_to_pcm

PHRASES = {}
if settings["instant_replies_on"]:  # only spend Sarvam calls on the phrases when they're used
    with ThreadPoolExecutor() as pool:
        PHRASES = dict(zip(settings["instant_replies"], pool.map(text_to_pcm, settings["instant_replies"])))


def pick() -> tuple[str, bytes]:
    """A random phrase and its audio (raw 16-bit samples)."""
    text = random.choice(list(PHRASES))
    return text, PHRASES[text]
