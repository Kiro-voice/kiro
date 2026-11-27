"""Normaliser: transcript → typed tokens.

* number words → values ("bees" → 20, "dhai sau" → 250), flagged when confusable
* units ("paav" → 0.25 kg, "darjan" → ×12 pieces)
* mid-sentence self-repair keeps the last value ("bees, nahi pandrah" → 15)
* wake word stripped ("Kiro, ...")
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from .numbers import MONEY_WORDS, UNITS, canonical, parse_number_at

WAKE_WORDS = {"kiro", "keero", "kirow", "kiroh", "kiru", "kyro", "किरो", "कीरो", "கிரோ", "কিরো", "kiro,"}
REPAIR_CUES = {
    "nahi", "nahin", "nai", "na", "no", "nope", "matlab", "mean", "sorry", "galat", "actually", "ruko",
    "नहीं", "नही", "मतलब", "இல்லை", "illa", "illai", "না", "mane",
}
# verbs that make a following "do"/"de" mean "give", not 2
_DO_VERB_PREV = {"de", "kar", "rehne", "rahne", "le", "likh", "jod", "hata", "bata", "dikha", "chalo", "bhej", "dal", "daal", "rakh"}

_SPLIT_RE = re.compile(r"(\d+(?:[.,]\d+)*)([a-zA-Z₹]+)")  # "150rs" → "150 rs", "20kg" → "20 kg"
_PUNCT_RE = re.compile(r"([,.!?।;:])(?=\s|$)")


@dataclass
class Token:
    text: str
    norm: str
    kind: str = "word"  # word | num | unit | money | punct
    value: float | None = None
    confusable: bool = False
    spoken: bool = False
    unit: str | None = None
    unit_mult: float = 1.0


@dataclass
class Normalized:
    raw: str
    text: str  # normalised surface text, numbers as digits
    tokens: list[Token] = field(default_factory=list)
    had_wake_word: bool = False
    repaired: bool = False
    repairs: list[tuple[float, float]] = field(default_factory=list)  # (dropped value, kept value)

    @property
    def numbers(self) -> list[Token]:
        return [t for t in self.tokens if t.kind == "num"]

    @property
    def words(self) -> list[str]:
        return [t.norm for t in self.tokens if t.kind == "word"]


def clean_text(text: str) -> str:
    text = unicodedata.normalize("NFC", text or "")
    text = "".join(ch for ch in text if unicodedata.category(ch)[0] != "C" or ch in " \t")
    return re.sub(r"\s+", " ", text).strip()[:500]


def tokenize(text: str) -> list[str]:
    text = clean_text(text).replace("₹", " ₹")
    text = _SPLIT_RE.sub(r"\1 \2", text)
    text = re.sub(r"₹\s*(\d)", r"₹\1", text)
    text = _PUNCT_RE.sub(r" \1", text)
    return [t for t in text.split(" ") if t]


def strip_wake_word(tokens: list[str]) -> tuple[list[str], bool]:
    if tokens and canonical(tokens[0]) in WAKE_WORDS | {"hey", "ok", "okay", "arey", "arre"}:
        k = 0
        while k < len(tokens) and canonical(tokens[k]) in {"hey", "ok", "okay", "arey", "arre"}:
            k += 1
        if k < len(tokens) and canonical(tokens[k]) in WAKE_WORDS:
            rest = tokens[k + 1 :]
            while rest and rest[0] in {",", ".", "!"}:
                rest = rest[1:]
            return rest, True
    return tokens, False


def normalize(text: str) -> Normalized:
    raw_tokens, wake = strip_wake_word(tokenize(text))
    out: list[Token] = []
    i = 0
    while i < len(raw_tokens):
        tok = raw_tokens[i]
        norm = canonical(tok)
        if tok in {",", ".", "!", "?", "।", ";", ":"}:
            out.append(Token(tok, tok, "punct"))
            i += 1
            continue
        # "de do", "rehne do": the verb, not the number 2
        if norm in {"do", "de"} and out and out[-1].norm in _DO_VERB_PREV:
            out.append(Token(tok, norm))
            i += 1
            continue
        parsed = parse_number_at(raw_tokens, i)
        if parsed:
            value, used, confusable, spoken = parsed
            # bare "do"/"a" at the very end with nothing to count is the verb ("le lo, de do")
            if used == 1 and norm in {"do"} and i == len(raw_tokens) - 1 and out and out[-1].kind != "num":
                out.append(Token(tok, norm))
                i += 1
                continue
            surface = " ".join(raw_tokens[i : i + used])
            out.append(Token(surface, norm, "num", value, confusable, spoken))
            i += used
            continue
        if norm in UNITS:
            unit, mult = UNITS[norm]
            # units only count right after a number, or "paav"/"darjan" standing alone ("paav kilo")
            if (out and out[-1].kind in {"num", "unit"}) or norm in {"paav", "pav", "pao", "darjan", "dozen"}:
                out.append(Token(tok, norm, "unit", unit=unit, unit_mult=mult))
                i += 1
                continue
        if norm in MONEY_WORDS:
            out.append(Token(tok, norm, "money"))
            i += 1
            continue
        out.append(Token(tok, norm))
        i += 1

    repairs: list[tuple[float, float]] = []
    out = _self_repair(out, repairs)
    out = _fold_units(out)
    text_out = " ".join(_surface(t) for t in out)
    return Normalized(raw=text, text=text_out, tokens=out, had_wake_word=wake, repaired=bool(repairs), repairs=repairs)


def _surface(t: Token) -> str:
    if t.kind == "num" and t.value is not None:
        v = t.value
        return str(int(v)) if v == int(v) else f"{v:g}"
    return t.norm


def _self_repair(tokens: list[Token], repairs: list[tuple[float, float]]) -> list[Token]:
    """NUM [UNIT] [,] CUE+ [,] NUM → keep the last NUM. Same for MONEY phrases.

    The dropped value is recorded in `repairs` so the Correction agent can still use it
    ("Parle-G 20 nahi 10 tha" refers to an entry saved earlier: old 20 → new 10).
    """
    changed = True
    while changed:
        changed = False
        for i, t in enumerate(tokens):
            if t.kind != "num":
                continue
            j = i + 1
            if j < len(tokens) and tokens[j].kind in {"unit", "money"}:
                j += 1
            k = j
            saw_cue = False
            while k < len(tokens) and (tokens[k].kind == "punct" or tokens[k].norm in REPAIR_CUES):
                saw_cue = saw_cue or tokens[k].norm in REPAIR_CUES
                k += 1
            if saw_cue and k < len(tokens) and tokens[k].kind == "num":
                # "na ki" / "nahi ki" is the correction pattern "X tha na ki Y", not a self-repair
                cue_words = [x.norm for x in tokens[j:k] if x.kind != "punct"]
                if cue_words in (["na"], ["na", "ki"]) or "ki" in cue_words:
                    continue
                repairs.append((t.value or 0.0, tokens[k].value or 0.0))
                del tokens[i:k]
                changed = True
                break
    return tokens


def _fold_units(tokens: list[Token]) -> list[Token]:
    """Apply unit multipliers: '2 darjan' → 24 piece, '3 paav' → 0.75 kg, 'paav kilo' → 0.25 kg."""
    out: list[Token] = []
    for t in tokens:
        if t.kind == "unit":
            if out and out[-1].kind == "num" and out[-1].unit is None:
                num = out[-1]
                num.value = (num.value or 0) * t.unit_mult
                num.unit = t.unit
                continue
            if t.unit_mult != 1:  # standalone "paav" / "darjan" = one of them
                out.append(Token(t.text, t.norm, "num", t.unit_mult, False, True, unit=t.unit))
                continue
            continue  # "kilo" after a folded "paav" ("paav kilo") adds nothing
        out.append(t)
    return out


YES_WORDS = {
    "haan", "han", "haa", "ha", "haanji", "haji", "ji", "yes", "yeah", "yep", "ok", "okay", "theek", "thik", "sahi",
    "bilkul", "correct", "right", "done", "kar", "save", "likho", "likh", "हाँ", "हां", "हा", "जी", "सही", "ठीक",
    "ஆமாம்", "ஆம்", "சரி", "aamam", "sari", "यस", "ओके", "ठीक", "हाँजी", "হ্যাঁ", "হ্যা", "ঠিক", "hyan", "thik",
}
NO_WORDS = {
    "nahi", "nahin", "nai", "na", "no", "nope", "mat", "cancel", "galat", "wrong", "नहीं", "नही", "मत", "गलत",
    "இல்லை", "வேண்டாம்", "illa", "vendam", "না", "noy", "bhul",
}


_YES_FILLER = {"hai", "he", "ji", "jee", "जी", "bhai", "please", "to", "toh", "kar", "do", "de", "dijiye", "karo", "sab",
               "lo", "bilkul", "ekdum", "theek", "thik", "hai.", "ho", "gaya", "it", "is", "that's", "thats"}


def yes_no(norm: Normalized) -> str | None:
    """Classify a short reply as 'yes' / 'no' / None (not a yes-no answer)."""
    words = [t.norm for t in norm.tokens if t.kind != "punct"]
    if not words or any(t.kind == "num" for t in norm.tokens):
        return None
    if words[0] in NO_WORDS:
        return "no"
    if len(words) <= 5 and all(w in YES_WORDS or w in _YES_FILLER for w in words) and any(
        w in YES_WORDS and w not in {"ji", "जी", "kar", "likh"} for w in words
    ):
        return "yes"
    if words == ["ji"] or words == ["जी"]:
        return "yes"
    return None
