"""End-of-turn model: after the client's pause detector fires, decide whether the sentence
is finished or the speaker is mid-thought ("do Parle-G aur…"), in which case the client
keeps listening for up to 2 s and the next segment is appended.

A small hand-weighted logistic model over trailing-token features. It is deliberately
cheap (runs on every pause) and biased towards "complete" unless there is clear evidence.
"""

from __future__ import annotations

import math

from .normalizer import Normalized

TRAILING_CONJUNCTIONS = {"aur", "and", "or", "ya", "phir", "fir", "then", "plus", "with", "bhi", "also", "और", "या", "மற்றும்", "আর", "ar", "ba"}
TRAILING_POSTPOSITIONS = {"ke", "ka", "ki", "ko", "se", "mein", "me", "ne", "wala", "wale", "के", "का", "की", "को", "से", "में", "ne", "of", "for", "to", "from"}
TRAILING_FILLERS = {"umm", "um", "uh", "matlab", "woh", "wo", "jo", "ki", "like", "hmm", "aa", "toh", "to"}
HESITATION_PUNCT = {"…", "...", ","}


def completion_probability(norm: Normalized, expecting_answer: bool = False) -> float:
    toks = [t for t in norm.tokens]
    if not toks:
        return 1.0
    last = toks[-1]
    raw = norm.raw.rstrip()
    z = 2.0  # prior: complete
    if raw.endswith(("...", "…", ",")):
        z -= 2.5
    if last.norm in TRAILING_CONJUNCTIONS:
        z -= 4.0
    elif last.norm in TRAILING_POSTPOSITIONS and not (len(toks) > 1 and toks[-2].kind == "num"):
        z -= 2.5  # "Gupta ji ke…" is unfinished; "100 ka" is a finished price
    elif last.norm in TRAILING_FILLERS:
        z -= 1.8
    # a lone number with nothing to count ("do… ") is usually unfinished, unless it answers a question
    if last.kind == "num" and len(toks) == 1 and not expecting_answer:
        z -= 2.2
    if last.kind == "num" and len(toks) > 1 and toks[-2].kind == "word" and toks[-2].norm in TRAILING_CONJUNCTIONS:
        z -= 2.0
    if expecting_answer:
        z += 1.5
    if raw.endswith(("?", ".", "।", "!")):
        z += 1.0
    return 1.0 / (1.0 + math.exp(-z))


def is_complete(norm: Normalized, expecting_answer: bool = False, threshold: float = 0.5) -> bool:
    return completion_probability(norm, expecting_answer) >= threshold
