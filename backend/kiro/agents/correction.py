"""Correction agent: amend or undo entries that were already saved.

"Jo saaman aaya wo 150 ka tha na ki 100 ka" → find today's entry that best matches
(old value 100, type stock_in, recency), insert an amended copy linked to it, supersede
the original (stock and khata recompute because they are derived), and say what changed.
If no entry clearly wins: "Kaunsa? 10:42 wala ya 11:05 wala?"
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from ..db.store import day_start, time_label
from ..i18n import fmt_num, t
from ..nlu.parser import Parsed
from .common import AgentResult, TurnContext, entry_label, entry_option, question
from .fill import pick_option

STOCK_HINTS = {"aaya", "aaye", "aayi", "saaman", "samaan", "maal", "stock", "aa", "आया", "आए"}
SALE_HINTS = {"becha", "beche", "bika", "bike", "sold", "bikri", "बेचा", "बेचे"}
PAY_HINTS = {"jama", "payment", "chukaya", "mile", "mila", "paid"}
CLEAR_SCORE = 2.0
CLEAR_MARGIN = 1.0


@dataclass
class Fix:
    new: float | None
    old: float | None
    money: bool
    item_ids: list[str]
    customer_id: str | None
    type_hint: str | None


def extract_fix(p: Parsed) -> Fix:
    toks = p.norm.tokens
    words = [tk.norm for tk in toks]
    nums = [(k, tk) for k, tk in enumerate(toks) if tk.kind == "num"]

    def money_at(k: int) -> bool:
        nxt = toks[k + 1].norm if k + 1 < len(toks) else ""
        return nxt in {"ka", "ke", "ki", "का", "के"} or (k + 1 < len(toks) and toks[k + 1].kind == "money") or (k > 0 and toks[k - 1].kind == "money")

    new = old = None
    money = False
    if p.norm.repairs:  # "Parle-G 20 nahi 10 tha" (normaliser kept 10, recorded 20)
        old, new = p.norm.repairs[-1]
        money = any(money_at(k) for k, _ in nums)
    elif len(nums) >= 2:
        (k1, a), (k2, b) = nums[0], nums[1]
        between = words[k1 + 1 : k2]
        if ("na" in between and "ki" in between) or "instead" in between or "not" in between:
            new, old = a.value, b.value  # "X tha na ki Y"
        elif "se" in between:
            old, new = a.value, b.value  # "20 se 10 karo"
        elif any(w in {"nahi", "nahin", "नहीं", "galat"} for w in between):
            old, new = a.value, b.value  # "20 nahi 25"
        else:
            old, new = a.value, b.value
        money = money_at(k1) or money_at(k2)
    elif len(nums) == 1:
        new = nums[0][1].value  # "wo to 15 tha"
        money = money_at(nums[0][0])

    type_hint = None
    if any(w in STOCK_HINTS for w in words):
        type_hint = "stock_in"
    elif any(w in PAY_HINTS for w in words) or (p.customer is not None and not p.items and "ne" in words):
        type_hint = "payment"
    elif any(w in SALE_HINTS for w in words):
        type_hint = "sale"
    items = [it.match.best.id for it in p.items if it.match.best is not None and it.match.status != "unknown"]
    cust = p.customer.best.id if p.customer is not None and p.customer.best is not None and p.customer.status == "selected" else None
    return Fix(new, old, money, items, cust, type_hint)


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= max(0.01, 0.005 * max(abs(a), abs(b)))


def score_entry(e: dict, fix: Fix, rank: int) -> tuple[float, str | None]:
    """Return (score, field) where field ∈ {'qty', 'price', 'total', None}."""
    score = 1.0 * math.exp(-rank / 3)  # recency
    field = None
    if fix.old is not None:
        if _close(e["total"], fix.old):
            score += 3.0
            field = "total"
        else:
            for it in e["items"]:
                if not fix.money and _close(it["qty"], fix.old):
                    score += 3.0
                    field = "qty"
                    break
                if _close(it["unit_price"], fix.old) and it["unit_price"] > 0:
                    score += 2.5
                    field = "price"
                    break
                if _close(it["qty"], fix.old):
                    score += 2.0
                    field = "qty"
                    break
    if fix.item_ids:
        score += 2.0 if any(it["product_id"] in fix.item_ids for it in e["items"]) else -1.0
    if fix.customer_id:
        score += 2.0 if e.get("customer_id") == fix.customer_id else -1.0
    if fix.type_hint:
        score += 1.5 if e["type"] == fix.type_hint else -3.0
    return score, field


def candidates(ctx: TurnContext) -> list[dict]:
    return ctx.bus.call("correction", "list_entries", days=1, types=["stock_in", "sale", "payment"])


def handle(state: dict) -> AgentResult:
    ctx: TurnContext = state["ctx"]
    p: Parsed = state["parsed"]
    if state.get("pending"):
        return resume(state)
    if state["intent"] == "undo":
        return undo_last(ctx)
    fix = extract_fix(p)
    if fix.new is None:
        return AgentResult("not_understood", t(ctx.lang, "not_understood"))
    entries = candidates(ctx)
    if not entries:
        return AgentResult("answer", t(ctx.lang, "no_correction_target"))
    scored = sorted(((*score_entry(e, fix, r), e) for r, e in enumerate(entries)), key=lambda x: -x[0])
    top = scored[0]
    second = scored[1] if len(scored) > 1 else None
    if top[0] >= CLEAR_SCORE and (second is None or top[0] - second[0] >= CLEAR_MARGIN):
        return apply_fix(top[2], fix, top[1], ctx)
    if top[0] < 0.5:
        return AgentResult("answer", t(ctx.lang, "no_correction_target"))
    options = [entry_option(top[2])] + ([entry_option(second[2])] if second else [])
    if second:
        a, b = time_label(top[2]["created_at"]), time_label(second[2]["created_at"])
        if a == b:  # same minute: name them by what they contain
            a, b = _short(top[2]), _short(second[2])
        prompt = t(ctx.lang, "choose_entry", a=a, b=b)
    else:
        prompt = t(ctx.lang, "readback_amend", item=entry_label(top[2]), old="", new=fmt_num(fix.new))
    extra = {"fix": fix.__dict__}
    return question("choose_entry", prompt, None, {"type": "entry_choose"}, options, owner="correction", extra=extra)


def _short(e: dict) -> str:
    if e["items"]:
        return e["items"][0]["name"]
    return e.get("customer_name") or time_label(e["created_at"])


def resume(state: dict) -> AgentResult:
    ctx: TurnContext = state["ctx"]
    pending = state["pending"]
    options = [[o["id"], o["label"]] for o in pending["question"]["options"]]
    chosen = pick_option(state["parsed"], options, state.get("answer_option"))
    if chosen is None:
        # "10:42 wala": match the spoken time against option labels
        text = state["parsed"].norm.raw.replace(".", ":").replace(" ", "")
        chosen = next((o[0] for o in options if o[1].split(" ·")[0].replace(":", "") in text.replace(":", "")), None)
    if chosen is None:
        return AgentResult("not_understood", pending["question"]["prompt"], question=pending["question"], pending=pending)
    fix = Fix(**pending["extra"]["fix"])
    entries = [e for e in candidates(ctx) if e["id"] == chosen]
    if not entries:
        return AgentResult("answer", t(ctx.lang, "no_correction_target"))
    _, field = score_entry(entries[0], fix, 0)
    return apply_fix(entries[0], fix, field, ctx)


def apply_fix(e: dict, fix: Fix, field: str | None, ctx: TurnContext) -> AgentResult:
    new = float(fix.new)  # type: ignore[arg-type]
    lines = [{"product_id": it["product_id"], "qty": it["qty"], "unit_price": it["unit_price"]} for it in e["items"]]
    total = None
    item_name = e["items"][0]["name"] if e["items"] else (e.get("customer_name") or "Entry")
    old_val: float
    if e["type"] == "payment":
        old_val, total, lines = e["total"], new, None
    else:
        if field is None:
            field = "total" if fix.money else "qty"
        idx = 0
        if fix.item_ids:
            idx = next((i for i, it in enumerate(e["items"]) if it["product_id"] in fix.item_ids), 0)
        elif fix.old is not None:
            idx = next((i for i, it in enumerate(e["items"]) if _close(it["qty"], fix.old) or _close(it["unit_price"], fix.old)), 0)
        if field == "qty":
            old_val = lines[idx]["qty"]
            lines[idx]["qty"] = new
            item_name = e["items"][idx]["name"]
        elif field == "price":
            old_val = lines[idx]["unit_price"]
            lines[idx]["unit_price"] = new
            item_name = e["items"][idx]["name"]
        else:  # total: scale line prices so they add up to the corrected total
            old_val = e["total"]
            if old_val > 0:
                for ln in lines:
                    ln["unit_price"] = round(ln["unit_price"] * new / old_val, 4)
            else:
                share = new / sum(ln["qty"] for ln in lines)
                for ln in lines:
                    ln["unit_price"] = round(share, 4)
            item_name = item_name if len(e["items"]) == 1 else ("Saaman" if e["type"] == "stock_in" else "Bill")
    ctx.bus.call("correction", "amend_entry", entry_id=e["id"], lines=lines, total=total, source="command", utterance_id=ctx.utterance_id)
    return AgentResult("saved", t(ctx.lang, "amended", item=item_name, old=fmt_num(old_val), new=fmt_num(new)), sound="chime")


def undo_last(ctx: TurnContext) -> AgentResult:
    rows = ctx.ledger.entries(ctx.shop_id, since=day_start(0), types=["stock_in", "sale", "payment"], limit=1)
    if not rows:
        return AgentResult("answer", t(ctx.lang, "nothing_to_undo"))
    e = rows[0]
    ctx.bus.call("correction", "undo_entry", entry_id=e["id"], source="command", utterance_id=ctx.utterance_id)
    return AgentResult("saved", t(ctx.lang, "undone", label=entry_label(e)), sound="chime")


def undo_entry(ctx: TurnContext, entry_id: str) -> AgentResult:
    rows = ctx.ledger.entries(ctx.shop_id, ids=[entry_id], include_inactive=True)
    if not rows or rows[0]["status"] != "active" or rows[0]["type"] in {"void", "opening"}:
        return AgentResult("answer", t(ctx.lang, "nothing_to_undo"))
    ctx.bus.call("correction", "undo_entry", entry_id=entry_id, source="manual", utterance_id=None)
    return AgentResult("saved", t(ctx.lang, "undone", label=entry_label(rows[0])), sound="chime")
