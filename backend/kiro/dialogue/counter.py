"""Counter mode: Kiro overhears the counter and logs sales on its own.

Rules (from the product brief):
* A sale is logged only when the *shopkeeper* states the price or hands over the goods
  ("bees rupaye", "le lo"), at the final agreed price after any haggling.
* Customer speech alone never creates an entry. TV, music and other voices never do.
* Talk without a product, number or money word is discarded.
* "Rehne do" / "nahi chahiye" or a price-only question → no sale.
* Confidence: high → saved silently with a chime; medium → "Check karo" tray, read out
  when the counter is quiet; low → ignored.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from ..config import settings
from ..nlu.parser import Parsed
from ..agents.common import Draft, DraftLine, TurnContext


@dataclass
class Heard:
    at: float
    speaker: str  # shopkeeper | other | unknown
    parsed: Parsed
    stt_confidence: float


@dataclass
class CounterDecision:
    action: str  # none | save | tray | ignore
    draft: Draft | None = None
    confidence: float = 0.0
    reason: str = ""


@dataclass
class CounterTracker:
    window_s: float = 30.0
    heard: list[Heard] = field(default_factory=list)
    quoted: bool = False  # shopkeeper answered a price question; wait for a handover

    def reset(self) -> None:
        self.heard.clear()
        self.quoted = False

    def observe(self, p: Parsed, speaker: str, stt_confidence: float, ctx: TurnContext, now: float | None = None) -> CounterDecision:
        now = now or time.time()
        self.heard = [h for h in self.heard if now - h.at <= self.window_s]
        is_shopkeeper = speaker in {"shopkeeper", "unknown"}

        if p.refusal:
            self.reset()
            return CounterDecision("none", reason="refusal")
        control_only = (p.handover or p.agreement) and not p.has_commerce_words
        if not p.has_commerce_words and not control_only:
            return CounterDecision("ignore", reason="no commerce words")

        if not control_only:
            self.heard.append(Heard(now, speaker, p, stt_confidence))
        if not is_shopkeeper:
            if p.price_question:
                self.quoted = False
            return CounterDecision("none", reason="customer speech")

        prev_other = next((h for h in reversed(self.heard[:-1] if not control_only else self.heard) if h.speaker == "other"), None)
        price_stated = bool(p.amounts) or any(it.price is not None for it in p.items)
        answering_price_question = prev_other is not None and prev_other.parsed.price_question and not p.handover
        if price_stated and answering_price_question:
            self.quoted = True  # "Parle-G kitne ka?" "Dus rupaye." — information, not a sale
            return CounterDecision("none", reason="price quoted")
        if not (p.handover or (price_stated and not self.quoted) or (self.quoted and p.agreement)):
            return CounterDecision("none", reason="waiting for price or handover")

        decision = self._build(ctx)
        self.reset()
        return decision

    # ----------------------------------------------------------------- build
    def _build(self, ctx: TurnContext) -> CounterDecision:
        items: dict[str, DraftLine] = {}
        qty_explicit = True
        any_ambiguous = False
        final_price: float | None = None
        last_offer: float | None = None
        customer_id = customer_name = None
        mode = None
        conf_stt = 1.0
        # a self-contained shopkeeper line ("ek Maggi 14 rupaye, le lo") only refers to its own items
        trigger_items = {it.match.best.id for it in self.heard[-1].parsed.items if it.match.best} if self.heard else set()
        for h in self.heard:
            p = h.parsed
            if not p.items and p.loose_numbers:
                # a bare number at the counter after the goods were named is a price ("le lo 300", "130 kar do")
                for value, _c in p.loose_numbers:
                    if h.speaker == "other":
                        last_offer = value
                    else:
                        final_price = value
            conf_stt = min(conf_stt, h.stt_confidence)
            for it in p.items:
                m = it.match
                if m.status == "ambiguous":
                    any_ambiguous = True
                if m.status != "selected" or not m.best:
                    continue
                prod = ctx.product(m.best.id)
                if not prod or (trigger_items and prod["id"] not in trigger_items):
                    continue
                line = items.get(prod["id"]) or DraftLine(prod["id"], prod["name"], unit=prod["unit"])
                if it.qty is not None:
                    line.qty = it.qty  # latest mention wins ("do… nahi teen de do")
                if it.price is not None:
                    if it.price_kind == "unit":
                        line.unit_price = it.price
                    elif h.speaker != "other":
                        final_price = it.price
                    else:
                        last_offer = it.price
                items[prod["id"]] = line
            for amount, _conf in p.amounts:
                if h.speaker == "other":
                    last_offer = amount  # "15 kar do bhaiya"
                else:
                    final_price = amount
            if p.customer is not None and p.customer.status == "selected" and p.customer.best:
                customer_id, customer_name = p.customer.best.id, p.customer.best.name
            mode = p.payment_mode or mode
        if not items:
            return CounterDecision("ignore", reason="money without a product")

        agreed_to_offer = final_price is None and last_offer is not None
        if agreed_to_offer:
            final_price = last_offer
        lines = list(items.values())
        for l in lines:
            if l.qty is None:
                l.qty = 1.0
                qty_explicit = False
        catalogue_total = sum((l.qty or 1) * float((ctx.product(l.product_id) or {}).get("price") or 0) for l in lines)
        if final_price is not None:
            if catalogue_total > 0:
                for l in lines:
                    share = (l.qty or 1) * float((ctx.product(l.product_id) or {}).get("price") or 0) / catalogue_total
                    l.unit_price = round(final_price * share / (l.qty or 1), 2)
            else:
                for l in lines:
                    l.unit_price = round(final_price / sum(x.qty or 1 for x in lines), 2)
        for l in lines:
            if l.unit_price is None:
                l.unit_price = float((ctx.product(l.product_id) or {}).get("price") or 0)

        if mode == "udhaar" and not customer_id:
            mode = None
        d = Draft("sale", lines, customer_id=customer_id, customer_name=customer_name,
                  payment_mode=mode or ("udhaar" if customer_id else "cash"), source="counter")

        conf = 0.5
        conf += 0.2 if not any_ambiguous else 0.0
        conf += 0.15 if qty_explicit else 0.0
        if final_price is not None and catalogue_total > 0:
            ratio = final_price / catalogue_total
            conf += 0.15 if 0.7 <= ratio <= 1.3 else -0.15
        elif final_price is None:
            conf += 0.0  # catalogue price used
        conf -= (1 - conf_stt) * 0.5
        stock = ctx.ledger.stock_map(ctx.shop_id)
        if any((l.qty or 0) > stock.get(l.product_id, 0.0) for l in lines):
            conf -= 0.2
        if any(h.speaker == "unknown" for h in self.heard):
            conf -= 0.05
        if sum((l.qty or 0) * (l.unit_price or 0) for l in lines) > settings.large_total_rupees:
            conf = min(conf, settings.counter_save_confidence - 0.01)  # big bills always get a human look
        conf = round(max(0.0, min(1.0, conf)), 3)
        if conf >= settings.counter_save_confidence:
            return CounterDecision("save", d, conf)
        if conf >= settings.counter_tray_confidence:
            return CounterDecision("tray", d, conf, reason="Counter: pakka nahi")
        return CounterDecision("ignore", d, conf, reason="low confidence")
