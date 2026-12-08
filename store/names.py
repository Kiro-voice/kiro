"""Matching spoken names to saved ones, since the same name can be spelled a little differently each time."""

import unicodedata
from difflib import SequenceMatcher

from store.aliases import ALIASES

# Respectful words that don't change who someone is: "शर्मा जी" and "शर्मा" are the same customer.
HONORIFICS = {"जी", "ji", "जि", "साहब", "sahab", "भैया", "bhaiya", "दीदी", "didi", "भाई", "bhai", "बहन",
              "ಜಿ", "ಜೀ", "ಅಣ್ಣ", "ಅಕ್ಕ", "ஜி", "அண்ணா", "அக்கா", "জি", "দাদা", "দিদি"}

SAME_ABOVE = 0.8  # similarity (0 to 1) above which two names count as the same


def simplify(name: str) -> str:
    # Keep Indic vowel signs, which a plain \w pattern would strip.
    name = unicodedata.normalize("NFC", name).casefold()
    cleaned = "".join(" " if unicodedata.category(c)[0] in "PS" else c for c in name)
    words = cleaned.split()
    return "".join(w for w in words if w not in HONORIFICS) or "".join(words)


SPELLINGS = {simplify(spelling): tuple(simplify(s) for s in (name, *aliases))
             for name, aliases in ALIASES.items() for spelling in (name, *aliases)}


def similarity(a: str, b: str) -> float:
    """Compare known aliases, keeping the first-letter guard within each script."""
    a, b = simplify(a), simplify(b)
    if not a or not b:
        return 0.0
    return max((SequenceMatcher(None, x, y).ratio()
                for x in SPELLINGS.get(a, (a,)) for y in SPELLINGS.get(b, (b,))
                if x[0] == y[0]), default=0.0)


def best_match(spoken: str, saved: dict[str, object]) -> object | None:
    """saved maps each saved name (any spelling of it) to its record. Returns the closest record, or None."""
    best, best_score = None, 0.0
    for name, record in saved.items():
        score = similarity(spoken, name)
        if score > best_score:
            best, best_score = record, score
        elif score == best_score and record is not best:
            best = None  # equally good matches to different records need clarification
    return best if best_score >= SAME_ABOVE else None


def close_names(spoken: str, names: list[str], above: float = 0.5) -> list[str]:
    """Names that look a bit like the spoken one (not enough to be the same), to mention when asking."""
    return [n for n in names if above <= similarity(spoken, n) < SAME_ABOVE]


def mentioned(text: str, name: str) -> bool:
    """Match a named entity against short spans, using the same multilingual aliases as lookups."""
    words = text.split()
    return any(similarity(" ".join(words[start:end]), name) >= SAME_ABOVE
               for start in range(len(words)) for end in range(start + 1, min(len(words), start + 4) + 1))
