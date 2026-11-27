"""Quality gate. Wispr returns no confidence score, so Kiro estimates one from the audio
conditions the client measured and from how plausible the text is.

Outcomes:
  silence      – nothing worth answering; say nothing
  no_words     – sound but no words ("Kuch samajh nahi aaya, phir boliye?")
  filler       – only fillers ("hmm", "umm"); ignore
  echo         – Kiro hearing its own reply; ignore
  ok           – pass on, with a confidence in [0, 1]
"""

from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher

from .normalizer import Normalized

FILLERS = {"hmm", "hm", "hmmm", "umm", "um", "uh", "uhh", "aa", "aaa", "ah", "oh", "haan haan", "acha", "accha", "achha",
           "huh", "mm", "arre", "arey", "हम्म", "अच्छा", "ம்ம்", "হুম"}
# Hallucinations ASR models emit on noise
NOISE_PHRASES = {"thank you", "thanks for watching", "subscribe", "music", "[music]", "applause", "bye", "you"}


@dataclass
class QualityResult:
    outcome: str
    confidence: float
    noisy: bool


def assess(
    transcript: str,
    norm: Normalized,
    *,
    speech_ms: float,
    snr_db: float | None,
    noise_db: float | None,
    last_spoken: str | None,
    expecting_answer: bool,
    vocab_hit_rate: float,
) -> QualityResult:
    text = (transcript or "").strip()
    # The browser STT path sends speech_ms=0 / snr 20: treat missing measurements as neutral.
    measured = speech_ms > 0
    noisy = bool(measured and ((snr_db is not None and snr_db < 8) or (noise_db is not None and noise_db > -30)))

    if not text:
        if measured and speech_ms >= 400:
            return QualityResult("no_words", 0.0, noisy)
        return QualityResult("silence", 0.0, noisy)

    low = text.lower().strip(" .!?,")
    if low in NOISE_PHRASES and not expecting_answer:
        return QualityResult("silence", 0.0, noisy)
    if last_spoken and _is_echo(low, last_spoken):
        return QualityResult("echo", 0.0, noisy)
    words = [t.norm for t in norm.tokens if t.kind != "punct"]
    if not expecting_answer and words and all(w in FILLERS for w in words):
        return QualityResult("filler", 0.2, noisy)

    conf = 0.92
    if measured:
        if snr_db is not None:
            conf -= max(0.0, (12 - snr_db)) * 0.03  # every dB under 12 dB SNR costs 3 %
        if noise_db is not None and noise_db > -35:
            conf -= min(0.2, (noise_db + 35) * 0.015)
        # many words from very little voiced audio is a hallucination smell
        if speech_ms and len(words) / max(speech_ms / 1000, 0.2) > 6:
            conf -= 0.25
    conf -= (1 - vocab_hit_rate) * 0.15
    conf = max(0.05, min(0.99, conf))
    return QualityResult("ok", round(conf, 3), noisy)


def _is_echo(heard: str, spoken: str) -> bool:
    """Kiro hearing its own reply, possibly transcribed in another script ("Ho gaya" → "हो गया")."""
    from .matcher import surface_key

    a, b = surface_key(heard), surface_key(spoken)
    if not a or not b:
        return False
    return SequenceMatcher(None, a, b).ratio() > 0.75 or SequenceMatcher(None, heard, spoken.lower()).ratio() > 0.75
