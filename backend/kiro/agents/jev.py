"""Jev – Kiro's small intent model.

Multinomial Naive Bayes over delexicalised word uni/bi-grams plus slot features.
Trains in ~50 ms at startup from `jev_data.EXAMPLES`, classifies in well under 1 ms.
Turns it can't route confidently go to the LLM fallback (agents/llm.py).
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass

from ..nlu.matcher import Candidate
from ..nlu.normalizer import normalize
from ..nlu.parser import Parsed, parse
from .jev_data import EXAMPLES

INTENTS = list(EXAMPLES.keys())


def features(p: Parsed) -> list[str]:
    toks = p.delex.split()
    feats = [f"w:{t}" for t in toks]
    padded = ["<s>"] + toks + ["</s>"]
    feats += [f"b:{a}_{b}" for a, b in zip(padded, padded[1:])]
    if p.items:
        feats.append("has:item")
    if p.customer is not None:
        feats.append("has:cust")
    if p.amounts:
        feats.append("has:money")
    if p.norm.numbers:
        feats.append("has:num")
    if p.payment_mode:
        feats.append(f"mode:{p.payment_mode}")
    if p.unknown_phrases:
        feats.append("has:unknown")
    if not toks:
        feats.append("empty")
    return feats


@dataclass
class JevResult:
    intent: str
    confidence: float
    ranked: list[tuple[str, float]]
    source: str = "jev"


class Jev:
    def __init__(self, products: list[Candidate], customers: list[Candidate], alpha: float = 0.3):
        self.alpha = alpha
        self.class_counts: Counter[str] = Counter()
        self.feat_counts: dict[str, Counter[str]] = defaultdict(Counter)
        self.vocab: set[str] = set()
        for intent, examples in EXAMPLES.items():
            for text in examples:
                p = parse(normalize(text), products, customers)
                self._add(intent, features(p))
        self.total_docs = sum(self.class_counts.values())
        self.feat_totals = {c: sum(fc.values()) for c, fc in self.feat_counts.items()}

    def _add(self, intent: str, feats: list[str]) -> None:
        self.class_counts[intent] += 1
        for f in feats:
            self.feat_counts[intent][f] += 1
            self.vocab.add(f)

    def classify(self, p: Parsed) -> JevResult:
        feats = [f for f in features(p) if f in self.vocab]
        v = len(self.vocab)
        scores: dict[str, float] = {}
        for c in INTENTS:
            s = math.log(self.class_counts[c] / self.total_docs)
            denom = self.feat_totals[c] + self.alpha * v
            for f in feats:
                s += math.log((self.feat_counts[c][f] + self.alpha) / denom)
            scores[c] = s
        mx = max(scores.values())
        exp = {c: math.exp(s - mx) for c, s in scores.items()}
        z = sum(exp.values())
        ranked = sorted(((c, e / z) for c, e in exp.items()), key=lambda x: x[1], reverse=True)
        intent, conf = ranked[0]
        if not feats:
            return JevResult("other", 0.2, ranked)
        return JevResult(intent, conf, ranked)
