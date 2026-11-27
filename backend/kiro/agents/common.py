"""Shared agent machinery: drafts (partial actions), risk checks, read-back cards, commits.

A Draft is what Kiro *thinks* the shopkeeper wants to record. Specialists fill it, ask
one question at a time for missing details, and finally turn it into read-back cards.
Nothing touches the ledger until a card is confirmed ("haan", tap, or 4 s of silence on
low-risk cards) and `commit` runs through the ToolBus.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from typing import Any

from ..config import settings
from ..db.store import Ledger, time_label
from ..i18n import fmt_num, join_list, t, unit_word
from ..nlu.parser import Parsed
from ..tools.bus import ToolBus

TITLES = {"stock_in": "Stock aaya", "sale": "Bikri", "payment": "Payment mila", "amend": "Sudhaar", "undo": "Hatana"}


@dataclass
class DraftLine:
    product_id: str | None
    name: str
    qty: float | None = None
    unit: str = "packet"
    unit_price: float | None = None
    price_total: float | None = None
    is_new: bool = False
    new_confirmed: bool = False
    qty_confusable: bool = False
    price_confusable: bool = False
    options: list[list[str]] = field(default_factory=list)  # [[id, name], ...] when ambiguous


@dataclass
class Draft:
    action: str  # stock_in | sale | payment
    lines: list[DraftLine] = field(default_factory=list)
    customer_id: str | None = None
    customer_name: str | None = None
    customer_options: list[list[str]] = field(default_factory=list)
    customer_new_name: str | None = None
    customer_new_confirmed: bool = False
    payment_mode: str | None = None
    amount: float | None = None
    amount_confusable: bool = False
    source: str = "command"
    transcript: str = ""
    utterance_id: str | None = None
    oversell_ok: bool = False
    group_id: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "Draft":
        lines = [DraftLine(**l) for l in d.get("lines", [])]
        return Draft(**{**d, "lines": lines})


@dataclass
class AgentResult:
    status: str  # needs_confirmation | question | saved | answer | cancelled | not_understood | ignored
    speak: str | None = None
    cards: list[dict] = field(default_factory=list)
    question: dict | None = None
    pending: dict | None = None  # server-side pending question state (draft + slot)
    saved: list[dict] = field(default_factory=list)
    sound: str | None = None


@dataclass
class TurnContext:
    ledger: Ledger
    bus: ToolBus
    shop_id: str
    lang: str
    mode: str = "command"
    source: str = "command"
    utterance_id: str | None = None
    transcript: str = ""
    _products: list[dict] | None = None
    _customers: list[dict] | None = None

    @property
    def products(self) -> list[dict]:
        if self._products is None:
            self._products = self.ledger.products(self.shop_id)
        return self._products

    @property
    def customers(self) -> list[dict]:
        if self._customers is None:
            self._customers = self.ledger.customers(self.shop_id)
        return self._customers

    def product(self, pid: str | None) -> dict | None:
        return next((p for p in self.products if p["id"] == pid), None) if pid else None

    def customer(self, cid: str | None) -> dict | None:
        return next((c for c in self.customers if c["id"] == cid), None) if cid else None

    def refresh(self) -> None:
        self._products = None
        self._customers = None


# ------------------------------------------------------------------ drafts
def draft_from_parsed(action: str, p: Parsed, ctx: TurnContext) -> Draft:
    d = Draft(action=action, source=ctx.source, transcript=ctx.transcript, utterance_id=ctx.utterance_id)
    for it in p.items:
        m = it.match
        prod = ctx.product(m.best.id) if m.status == "selected" and m.best else None
        line = DraftLine(
            product_id=prod["id"] if prod else None,
            name=prod["name"] if prod else it.query.strip().title(),
            qty=it.qty,
            unit=(prod["unit"] if prod else (it.unit or "packet")),
            qty_confusable=it.qty_confusable,
            price_confusable=it.price_confusable,
        )
        if m.status == "ambiguous":
            line.options = [[c.id, c.name] for c, _ in m.options[:2]]
            line.name = m.best.name if m.best else line.name
        elif m.status == "unknown":
            line.is_new = True
        if it.price is not None:
            if it.price_kind == "unit":
                line.unit_price = it.price
            else:
                line.price_total = it.price
        d.lines.append(line)
    for phrase in p.unknown_phrases:
        if action in {"stock_in", "sale"} and not d.lines:
            d.lines.append(DraftLine(product_id=None, name=phrase.strip().title(), is_new=True))
    # numbers that didn't attach to an item: if there is exactly one line without qty, it's that qty
    loose = list(p.loose_numbers)
    for line in d.lines:
        if line.qty is None and loose:
            line.qty, line.qty_confusable = loose.pop(0)
    # a single stated money amount with a single line is that line's total
    if action in {"stock_in", "sale"} and len(d.lines) == 1 and p.amounts and d.lines[0].price_total is None and d.lines[0].unit_price is None:
        d.lines[0].price_total, d.lines[0].price_confusable = p.amounts[0]
    if p.customer is not None:
        m = p.customer
        if m.status == "selected" and m.best:
            d.customer_id, d.customer_name = m.best.id, m.best.name
        elif m.status == "ambiguous":
            d.customer_options = [[c.id, c.name] for c, _ in m.options[:2]]
    d.payment_mode = p.payment_mode
    if action == "payment":
        money = p.amounts or p.loose_numbers
        if money:
            d.amount, d.amount_confusable = money[0]
        if p.payment_mode == "udhaar":
            d.payment_mode = None  # "udhaar chukaya" describes the payment, not its mode
    return d


# -------------------------------------------------------------------- risk
def risk_flags(d: Draft, ctx: TurnContext) -> tuple[list[str], bool]:
    flags: list[str] = []
    if any(l.qty_confusable or l.price_confusable for l in d.lines) or d.amount_confusable:
        flags.append("confusable_number")
    total = draft_total(d)
    if total is not None and total > settings.large_total_rupees:
        flags.append("large_total")
    if d.action == "sale":
        for l in d.lines:
            prod = ctx.product(l.product_id)
            if prod and prod.get("price") and l.unit_price is not None:
                ref = float(prod["price"])
                if abs(l.unit_price - ref) / ref > settings.price_deviation_ratio:
                    flags.append("price_deviation")
                    break
    explicit = bool(flags)
    if d.source == "offline":
        flags.append("offline")
    if d.oversell_ok:
        flags.append("oversell")
    return flags, explicit


def draft_total(d: Draft) -> float | None:
    if d.action == "payment":
        return d.amount
    if any(l.qty is None or l.unit_price is None for l in d.lines):
        return None
    return round(sum((l.qty or 0) * (l.unit_price or 0) for l in d.lines), 2)


# ------------------------------------------------------------------- cards
def items_phrase(d: Draft, lang: str) -> str:
    parts = [f"{fmt_num(l.qty)} {l.name}" for l in d.lines[:2]]
    if len(d.lines) > 2:
        parts.append(f"{len(d.lines) - 2} aur")
    return join_list(lang, parts)


def build_card(d: Draft, ctx: TurnContext) -> dict:
    flags, explicit = risk_flags(d, ctx)
    total = draft_total(d)
    lines = [
        {
            "product_id": l.product_id, "name": l.name, "qty": l.qty or 0, "unit": l.unit,
            "unit_price": l.unit_price, "total": round((l.qty or 0) * (l.unit_price or 0), 2) if l.unit_price is not None else None,
            "is_new": l.is_new,
        }
        for l in d.lines
    ]
    big = None
    if explicit:
        if d.action == "payment":
            big = f"₹{fmt_num(d.amount)} ← {d.customer_name}"
        else:
            big = " + ".join(f"{fmt_num(l.qty)} × {l.name}" for l in d.lines) + (f" = ₹{fmt_num(total)}" if total is not None else "")
    return {
        "id": f"card_{uuid.uuid4().hex[:10]}",
        "kind": d.action,
        "title": TITLES.get(d.action, d.action),
        "lines": lines,
        "customer": {"id": d.customer_id, "name": d.customer_name} if d.customer_id else None,
        "payment_mode": d.payment_mode if d.action == "sale" else None,
        "total": total,
        "countdown_ms": 0 if explicit else settings.confirm_countdown_ms,
        "requires_explicit": explicit,
        "risk_flags": flags,
        "big_digits": big,
        "group_id": d.group_id,
        "_draft": d.to_dict(),
    }


def readback(drafts: list[Draft], cards: list[dict], lang: str) -> str:
    if any(c["requires_explicit"] for c in cards):
        return t(lang, "explicit", big=" | ".join(c["big_digits"] or "" for c in cards if c["big_digits"]))
    if len(drafts) > 1:
        return t(lang, "readback_many", count=len(drafts),
                 items=join_list(lang, [items_phrase(d, lang) if d.lines else f"{d.customer_name} ₹{fmt_num(d.amount)}" for d in drafts]))
    d = drafts[0]
    if d.action == "stock_in":
        return t(lang, "readback_stock_in", items=items_phrase(d, lang))
    if d.action == "payment":
        return t(lang, "readback_payment", customer=d.customer_name, amount=fmt_num(d.amount))
    total = fmt_num(draft_total(d))
    if d.payment_mode == "udhaar":
        return t(lang, "readback_sale_udhaar", items=items_phrase(d, lang), total=total, customer=d.customer_name)
    return t(lang, "readback_sale", items=items_phrase(d, lang), total=total, mode=t(lang, f"mode_{d.payment_mode or 'cash'}"))


def cards_result(drafts: list[Draft], ctx: TurnContext) -> AgentResult:
    group = f"grp_{uuid.uuid4().hex[:8]}" if len(drafts) > 1 else None
    for d in drafts:
        d.group_id = group
    cards = [build_card(d, ctx) for d in drafts]
    if group is None:
        cards[0]["group_id"] = cards[0]["id"]
    return AgentResult("needs_confirmation", readback(drafts, cards, ctx.lang), cards=cards, sound="beep")


# ------------------------------------------------------------------ commit
def commit(drafts: list[Draft], ctx: TurnContext) -> AgentResult:
    saved: list[dict] = []
    for d in drafts:
        actor = "inventory" if d.action == "stock_in" else "sales"
        source = d.source if d.source in {"command", "counter", "manual", "offline"} else "command"
        lines = [{"product_id": l.product_id, "qty": l.qty, "unit_price": l.unit_price or 0} for l in d.lines]
        if d.action == "stock_in":
            saved.append(ctx.bus.call(actor, "add_stock", lines=lines, source=source, utterance_id=d.utterance_id))
        elif d.action == "sale":
            saved.append(ctx.bus.call(actor, "record_sale", lines=lines, payment_mode=d.payment_mode or "cash",
                                      customer_id=d.customer_id, source=source, utterance_id=d.utterance_id))
        elif d.action == "payment":
            saved.append(ctx.bus.call(actor, "record_payment", customer_id=d.customer_id, amount=d.amount,
                                      source=source, utterance_id=d.utterance_id))
    return AgentResult("saved", saved_line(drafts, saved, ctx), saved=saved, sound="chime")


def saved_line(drafts: list[Draft], saved: list[dict], ctx: TurnContext) -> str:
    lang = ctx.lang
    if len(saved) > 1:
        return t(lang, "saved_many", count=len(saved))
    d, e = drafts[0], saved[0]
    if d.action == "stock_in":
        stock = ctx.ledger.stock_map(ctx.shop_id)
        first = d.lines[0]
        return t(lang, "saved_stock", item=first.name, stock=fmt_num(stock.get(first.product_id, 0.0)))
    if d.action == "payment" or d.payment_mode == "udhaar":
        bal = ctx.ledger.balances(ctx.shop_id).get(d.customer_id, 0.0)
        return t(lang, "saved_payment" if d.action == "payment" else "saved_udhaar", customer=d.customer_name, balance=fmt_num(bal))
    return t(lang, "saved_sale", total=fmt_num(e["total"]))


# ------------------------------------------------------------- questions
def question(kind: str, prompt: str, draft: Draft | None, slot: dict, options: list[list[str]] | None = None,
             owner: str = "sales", extra: dict | None = None) -> AgentResult:
    qid = f"q_{uuid.uuid4().hex[:10]}"
    q = {
        "id": qid, "kind": kind, "prompt": prompt,
        "options": [{"id": o[0], "label": o[1]} for o in (options or [])],
        "timeout_ms": settings.question_timeout_ms,
    }
    pending = {"question": q, "owner": owner, "slot": slot, "draft": draft.to_dict() if draft else None, "extra": extra or {}}
    return AgentResult("question", prompt, question=q, pending=pending, sound="beep")


def entry_label(e: dict, lang: str = "hinglish") -> str:
    if e["type"] == "payment":
        return f"{e.get('customer_name') or ''} ₹{fmt_num(e['total'])}".strip()
    items = ", ".join(f"{fmt_num(i['qty'])} {i['name']}" for i in e["items"][:2])
    if len(e["items"]) > 2:
        items += f" +{len(e['items']) - 2}"
    if e["type"] == "void":
        return "Undo"
    who = f" · {e['customer_name']}" if e.get("customer_name") else ""
    return f"{items}{who}"


def entry_option(e: dict) -> list[str]:
    return [e["id"], f"{time_label(e['created_at'])} · {entry_label(e)}"]


def unit_label(lang: str, unit: str) -> str:
    return unit_word(lang, unit)

