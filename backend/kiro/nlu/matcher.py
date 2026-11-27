"""Entity matching on aliases and sound-alikes.

Scores a spoken phrase against product / customer names and aliases using
  1. exact alias match,
  2. an Indic-aware phonetic key (Parle ji ≈ Parle G, Megi ≈ Maggi, Burbon ≈ Bourbon),
  3. character similarity,
  4. token coverage (so "Amul" partially matches both Amul Butter and Amul Cheese).
Devanagari / Tamil / Bengali are transliterated to a rough Latin form first.

Decision: confident → select; close top two → ask between them; low → unknown.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import lru_cache
from typing import Iterable

SELECT_SCORE = 0.82
ASK_SCORE = 0.68
CLOSE_MARGIN = 0.08

# --- rough transliteration (enough for phonetic comparison, not for display)
_DEVA = {
    "अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo", "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au",
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ट": "t", "ठ": "th",
    "ड": "d", "ढ": "dh", "ण": "n", "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n", "प": "p", "फ": "ph",
    "ब": "b", "भ": "bh", "म": "m", "य": "y", "र": "r", "ल": "l", "व": "v", "श": "sh", "ष": "sh", "स": "s",
    "ह": "h", "ा": "aa", "ि": "i", "ी": "ee", "ु": "u", "ू": "oo", "े": "e", "ै": "ai", "ो": "o", "ौ": "au",
    "ं": "n", "ँ": "n", "़": "", "्": "", "ड़": "r", "ढ़": "rh", "ॉ": "o", "ृ": "ri", "ः": "h",
}
_TAMIL = {
    "அ": "a", "ஆ": "aa", "இ": "i", "ஈ": "ee", "உ": "u", "ஊ": "oo", "எ": "e", "ஏ": "e", "ஐ": "ai", "ஒ": "o",
    "ஓ": "o", "க": "k", "ங": "ng", "ச": "ch", "ஞ": "nj", "ட": "t", "ண": "n", "த": "th", "ந": "n", "ப": "p",
    "ம": "m", "ய": "y", "ர": "r", "ல": "l", "வ": "v", "ழ": "zh", "ள": "l", "ற": "r", "ன": "n", "ஜ": "j",
    "ஷ": "sh", "ஸ": "s", "ஹ": "h", "ா": "aa", "ி": "i", "ீ": "ee", "ு": "u", "ூ": "oo", "ெ": "e", "ே": "e",
    "ை": "ai", "ொ": "o", "ோ": "o", "்": "",
}
_BENGALI = {
    "অ": "o", "আ": "a", "ই": "i", "ঈ": "i", "উ": "u", "ঊ": "u", "এ": "e", "ঐ": "oi", "ও": "o", "ঔ": "ou",
    "ক": "k", "খ": "kh", "গ": "g", "ঘ": "gh", "চ": "ch", "ছ": "chh", "জ": "j", "ঝ": "jh", "ট": "t", "ঠ": "th",
    "ড": "d", "ঢ": "dh", "ণ": "n", "ত": "t", "থ": "th", "দ": "d", "ধ": "dh", "ন": "n", "প": "p", "ফ": "ph",
    "ব": "b", "ভ": "bh", "ম": "m", "য": "j", "র": "r", "ল": "l", "শ": "sh", "ষ": "sh", "স": "s", "হ": "h",
    "া": "a", "ি": "i", "ী": "i", "ু": "u", "ূ": "u", "ে": "e", "ৈ": "oi", "ো": "o", "ৌ": "ou", "ং": "ng",
    "ঁ": "n", "্": "", "ড়": "r", "য়": "y", "়": "",
}
_TRANSLIT = {**_DEVA, **_TAMIL, **_BENGALI}

# spelled letters as people say them ("Parle G" → "parle ji")
_LETTER_NAMES = {"g": "ji", "b": "bi", "c": "si", "d": "di", "j": "je", "k": "ke", "p": "pi", "t": "ti", "v": "vi", "x": "eks", "z": "jed"}


def translit(text: str) -> str:
    return "".join(_TRANSLIT.get(ch, ch) for ch in text)


def surface_key(text: str) -> str:
    text = translit(text.lower())
    text = re.sub(r"[-_/.]", " ", text)
    text = re.sub(r"[^a-z0-9 ]", "", text)
    words = [_LETTER_NAMES.get(w, w) for w in text.split()]
    return " ".join(words)


@lru_cache(maxsize=4096)
def phonetic(text: str) -> str:
    """Indic-English phonetic key: collapses aspiration, vowel length, v/w, z/j, doubled letters."""
    s = surface_key(text).replace(" ", "")
    for a, b in (
        ("ph", "f"), ("bh", "b"), ("kh", "k"), ("gh", "g"), ("th", "t"), ("dh", "d"), ("sh", "s"), ("chh", "c"),
        ("ch", "c"), ("jh", "j"), ("ck", "k"), ("q", "k"), ("x", "ks"), ("w", "v"), ("z", "j"), ("ee", "i"),
        ("oo", "u"), ("ou", "u"), ("aa", "a"), ("ai", "e"), ("ay", "e"), ("ei", "e"), ("y", "i"), ("ie", "i"),
    ):
        s = s.replace(a, b)
    s = re.sub(r"(.)\1+", r"\1", s)
    if len(s) > 2:
        s = s[0] + re.sub(r"[aeiou]", "", s[1:-1]) + (s[-1] if s[-1] not in "aeiouh" else "")
    return s


def _sim(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio() if a and b else 0.0


HONORIFICS = {"ji", "jee", "bhaiya", "bhai", "didi", "di", "aunty", "uncle", "babu", "da", "anna", "akka", "sahab", "saab", "boudi"}


def _strip_honorifics(words: list[str]) -> tuple[list[str], set[str]]:
    core = [w for w in words if w not in HONORIFICS]
    return (core or words), {w for w in words if w in HONORIFICS}


def phrase_score(query: str, candidate: str) -> float:
    q, c = surface_key(query), surface_key(candidate)
    if not q or not c:
        return 0.0
    if q == c:
        return 1.0
    q_core, q_hon = _strip_honorifics(q.split())
    c_core, c_hon = _strip_honorifics(c.split())
    qs, cs = " ".join(q_core), " ".join(c_core)
    if phonetic(qs) == phonetic(cs) and (not q_hon or not c_hon or q_hon & c_hon):
        return 0.93
    char = max(_sim(qs, cs), _sim(phonetic(qs), phonetic(cs)) * 0.8)
    hits = 0.0
    for qt in q_core:
        best = max((_tok_sim(qt, ct) for ct in c_core), default=0.0)
        hits += best if best >= 0.75 else 0.0
    token = 0.65 * hits / len(q_core) + 0.25 * hits / len(c_core)
    score = max(char, token)
    if q_hon and c_hon:
        score += 0.05 if q_hon & c_hon else -0.15
    return max(0.0, min(0.99, score))


def _tok_sim(a: str, b: str) -> float:
    if a == b:
        return 1.0
    if phonetic(a) == phonetic(b) and len(a) > 2:
        return 0.95
    return _sim(a, b)


@dataclass
class Candidate:
    id: str
    name: str
    aliases: tuple[str, ...]


@dataclass
class MatchResult:
    status: str  # "selected" | "ambiguous" | "unknown"
    best: Candidate | None
    score: float
    options: list[tuple[Candidate, float]]


def score_candidate(query: str, cand: Candidate) -> float:
    q = surface_key(query)
    best = phrase_score(query, cand.name)
    for alias in cand.aliases:
        if surface_key(alias) == q:
            return 1.0
        best = max(best, phrase_score(query, alias))
    return best


def rank(query: str, candidates: Iterable[Candidate]) -> list[tuple[Candidate, float]]:
    scored = [(c, score_candidate(query, c)) for c in candidates]
    return sorted(scored, key=lambda x: x[1], reverse=True)


def decide(ranked: list[tuple[Candidate, float]]) -> MatchResult:
    if not ranked or ranked[0][1] < ASK_SCORE:
        return MatchResult("unknown", None, ranked[0][1] if ranked else 0.0, ranked[:2])
    top, top_s = ranked[0]
    second_s = ranked[1][1] if len(ranked) > 1 else 0.0
    if second_s >= ASK_SCORE and top_s - second_s < CLOSE_MARGIN:
        return MatchResult("ambiguous", top, top_s, ranked[:2])
    if top_s >= SELECT_SCORE or top_s - second_s >= 0.2:
        return MatchResult("selected", top, top_s, ranked[:2])
    return MatchResult("ambiguous", top, top_s, ranked[:2])


def match(query: str, candidates: Iterable[Candidate]) -> MatchResult:
    return decide(rank(query, candidates))
