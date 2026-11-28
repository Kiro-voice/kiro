"""Matching spoken names to saved ones, since the same name can be spelled a little differently each time."""

import unicodedata
from difflib import SequenceMatcher

# Respectful words that don't change who someone is: "शर्मा जी" and "शर्मा" are the same customer.
HONORIFICS = {"जी", "ji", "जि", "साहब", "sahab", "भैया", "bhaiya", "दीदी", "didi", "भाई", "bhai", "बहन"}

SAME_ABOVE = 0.8  # similarity (0 to 1) above which two names count as the same


def simplify(name: str) -> str:
    # Only punctuation and symbols go (not Hindi vowel signs, which a plain \w pattern would strip).
    cleaned = "".join(" " if unicodedata.category(c)[0] in "PS" else c for c in name.lower())
    words = cleaned.split()
    return "".join(w for w in words if w not in HONORIFICS) or "".join(words)


def similarity(a: str, b: str) -> float:
    """0 to 1. Names starting with a different letter score 0: शर्मा and वर्मा are different people."""
    a, b = simplify(a), simplify(b)
    if not a or not b or a[0] != b[0]:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def best_match(spoken: str, saved: dict[str, object]) -> object | None:
    """saved maps each saved name (any spelling of it) to its record. Returns the closest record, or None."""
    best, best_score = None, 0.0
    for name, record in saved.items():
        score = similarity(spoken, name)
        if score > best_score:
            best, best_score = record, score
    return best if best_score >= SAME_ABOVE else None


def close_names(spoken: str, names: list[str], above: float = 0.5) -> list[str]:
    """Names that look a bit like the spoken one (not enough to be the same), to mention when asking."""
    return [n for n in names if above <= similarity(spoken, n) < SAME_ABOVE]
