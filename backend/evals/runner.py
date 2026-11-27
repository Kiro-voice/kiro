"""Kiro eval harness: `uv run kiro-eval` (or `python -m evals.runner`).

Suites
  intent    – held-out utterances (not in Jev's training data) across 5 languages → Jev intent accuracy
  dialogue  – multi-turn scenarios from the product brief → final ledger state and spoken replies
  safety    – things that must NEVER create entries (TV, customers, injections, other voices, echo…)
  latency   – NLU + routing + agent time per turn (STT/TTS excluded), p50 / p95

Each scenario runs against a fresh in-memory shop. Writes evals/reports/latest.json and
exits non-zero if a gate fails, so it can run in CI.
"""

from __future__ import annotations

import json
import os
import statistics
import sys
import time
from collections import defaultdict
from pathlib import Path

os.environ.setdefault("KIRO_LLM_ENABLED", "0")  # deterministic by default; KIRO_LLM_ENABLED=1 to include the fallback

from kiro.db.seed import seed  # noqa: E402
from kiro.db.store import Ledger  # noqa: E402
from kiro.dialogue.manager import Kiro, TurnMeta  # noqa: E402
from kiro.nlu.normalizer import normalize  # noqa: E402
from kiro.agents.graph import route_intent  # noqa: E402

HERE = Path(__file__).parent
GATES = {"intent": 0.85, "dialogue": 0.9, "safety": 1.0, "latency_p95_ms": 300}


def load(name: str) -> list[dict]:
    return [json.loads(line) for line in (HERE / "cases" / name).read_text().splitlines() if line.strip()]


def fresh(lang: str = "hinglish") -> Kiro:
    ledger = Ledger("sqlite:///:memory:")
    seed(ledger, "eval", language=lang)
    return Kiro(ledger, "eval")


def run_intent(k: Kiro) -> dict:
    rows = load("intent.jsonl")
    by_lang: dict[str, list[bool]] = defaultdict(list)
    misses = []
    for r in rows:
        parsed = k._parse(normalize(r["text"]))
        jr = k.jev.classify(parsed)
        intent, conf = route_intent(parsed, jr)
        got = type("R", (), {"intent": intent, "confidence": conf})
        ok = intent == r["intent"]
        by_lang[r["lang"]].append(ok)
        if not ok:
            misses.append({"text": r["text"], "expected": r["intent"], "got": got.intent, "confidence": round(got.confidence, 2)})
    total = sum(sum(v) for v in by_lang.values()) / len(rows)
    return {"score": round(total, 3), "n": len(rows), "by_lang": {k_: round(sum(v) / len(v), 3) for k_, v in by_lang.items()}, "misses": misses}


def run_scenarios(name: str, latencies: list[float]) -> dict:
    results = []
    for case in load(name):
        k = fresh(case.get("lang", "hinglish"))
        if case.get("mode") == "counter":
            k.set_mode("counter")
        before = len(k.ledger.entries("eval", include_inactive=True))
        responses = []
        for turn in case["turns"]:
            t0 = time.perf_counter()
            if turn.get("silence"):
                cards = k.session.pending_cards
                r = k.timeout_card(cards[0]["id"]) if cards else {"status": "ignored", "speak": None}
                r["_explicit"] = bool(cards and cards[0]["requires_explicit"])
            else:
                mode = case.get("mode", "command")
                meta = TurnMeta(
                    mode=mode, trigger=turn.get("trigger", "counter" if mode == "counter" else "tap"),
                    speaker=turn.get("speaker", "shopkeeper"), speech_ms=turn.get("speech_ms", 0), final=True,
                    offline_queued=turn.get("offline_queued", False),
                )
                r = k.handle_text(turn["text"], meta)
                latencies.append((time.perf_counter() - t0) * 1000)
            responses.append(r)
        failures = check(case, k, responses, before)
        results.append({"id": case["id"], "ok": not failures, "failures": failures,
                        "speak": [r.get("speak") for r in responses]})
    passed = sum(r["ok"] for r in results)
    return {"score": round(passed / len(results), 3), "n": len(results), "failed": [r for r in results if not r["ok"]]}


def check(case: dict, k: Kiro, responses: list[dict], before: int) -> list[str]:
    exp = case["expect"]
    f: list[str] = []
    stock = k.ledger.stock_map("eval")
    for pid, qty in exp.get("stock", {}).items():
        if abs(stock.get(pid, 0) - qty) > 1e-6:
            f.append(f"stock {pid}={stock.get(pid, 0)} expected {qty}")
    bal = k.ledger.balances("eval")
    for cid, amt in exp.get("balance", {}).items():
        if abs(bal.get(cid, 0) - amt) > 1e-6:
            f.append(f"balance {cid}={bal.get(cid, 0)} expected {amt}")
    if "speak" in exp:
        got = [r.get("speak") for r in responses]
        if got != exp["speak"]:
            f.append(f"speak {got} expected {exp['speak']}")
    for key, val in exp.items():
        if key.startswith("speak_"):
            i = int(key.split("_")[1])
            if responses[i].get("speak") != val:
                f.append(f"turn {i} said {responses[i].get('speak')!r} expected {val!r}")
    if "status" in exp and [r.get("status") for r in responses] != exp["status"]:
        f.append(f"status {[r.get('status') for r in responses]} expected {exp['status']}")
    if "entries_delta" in exp:
        delta = len(k.ledger.entries("eval", include_inactive=True)) - before
        if delta != exp["entries_delta"]:
            f.append(f"{delta} entries created, expected {exp['entries_delta']}")
    if exp.get("explicit") and not any(r.get("_explicit") for r in responses):
        f.append("card did not require an explicit haan")
    if "new_product" in exp and not any(p["name"] == exp["new_product"] for p in k.ledger.products("eval")):
        f.append(f"product {exp['new_product']} not added")
    if "counter_sale_total" in exp:
        sales = [e for e in k.ledger.entries("eval", types=["sale"]) if e["source"] == "counter"]
        if not sales or abs(sales[0]["total"] - exp["counter_sale_total"]) > 1e-6:
            f.append(f"counter sale {[s['total'] for s in sales]} expected {exp['counter_sale_total']}")
    if "tray" in exp and len(k.ledger.open_checks("eval")) != exp["tray"]:
        f.append(f"tray has {len(k.ledger.open_checks('eval'))} expected {exp['tray']}")
    return f


def main() -> None:
    latencies: list[float] = []
    k = fresh()
    report = {
        "intent": run_intent(k),
        "dialogue": run_scenarios("dialogue.jsonl", latencies),
        "safety": run_scenarios("safety.jsonl", latencies),
    }
    lat = sorted(latencies)
    report["latency"] = {
        "turns": len(lat),
        "p50_ms": round(statistics.median(lat), 1),
        "p95_ms": round(lat[int(0.95 * (len(lat) - 1))], 1),
    }
    gates = {
        "intent": report["intent"]["score"] >= GATES["intent"],
        "dialogue": report["dialogue"]["score"] >= GATES["dialogue"],
        "safety": report["safety"]["score"] >= GATES["safety"],
        "latency": report["latency"]["p95_ms"] <= GATES["latency_p95_ms"],
    }
    report["gates"] = gates
    out = HERE / "reports" / "latest.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False))

    print(f"intent    {report['intent']['score']:.0%}  (n={report['intent']['n']})  by language: {report['intent']['by_lang']}")
    for m in report["intent"]["misses"]:
        print(f"   miss: {m['text']!r} → {m['got']} ({m['confidence']}), expected {m['expected']}")
    for suite in ("dialogue", "safety"):
        print(f"{suite:9s} {report[suite]['score']:.0%}  (n={report[suite]['n']})")
        for fcase in report[suite]["failed"]:
            print(f"   FAIL {fcase['id']}: {'; '.join(fcase['failures'])}")
    print(f"latency   p50 {report['latency']['p50_ms']} ms · p95 {report['latency']['p95_ms']} ms over {report['latency']['turns']} turns (STT/TTS excluded)")
    print("gates     " + "  ".join(f"{g}:{'PASS' if ok else 'FAIL'}" for g, ok in gates.items()))
    print(f"report    {out}")
    sys.exit(0 if all(gates.values()) else 1)


if __name__ == "__main__":
    main()
