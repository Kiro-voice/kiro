"""Slot filling shared by the Inventory and Sales agents: find the next missing detail,
ask exactly one question for it, and apply the shopkeeper's answer to the draft."""

from __future__ import annotations

from ..i18n import fmt_num, t, unit_word
from ..nlu.matcher import Candidate, match, phrase_score
from ..nlu.normalizer import yes_no
from ..nlu.parser import Parsed
from .common import AgentResult, Draft, TurnContext, question

YES_NO = [["yes", "Haan"], ["no", "Nahi"]]
ORDINALS = {"pehla": 0, "pahla": 0, "first": 0, "1st": 0, "pehle": 0, "upar": 0, "dusra": 1, "doosra": 1, "second": 1,
            "2nd": 1, "dusre": 1, "neeche": 1, "पहला": 0, "दूसरा": 1}


def next_gap(d: Draft, ctx: TurnContext, owner: str) -> AgentResult | None:
    lang = ctx.lang
    for i, l in enumerate(d.lines):
        if l.options and not l.product_id:
            return question("choose_product", t(lang, "choose_two", a=l.options[0][1], b=l.options[1][1]), d,
                            {"type": "line_product", "index": i}, l.options, owner)
        if l.is_new and not l.product_id and not l.new_confirmed:
            return question("confirm_new_product", t(lang, "new_product", item=l.name), d, {"type": "line_new", "index": i}, YES_NO, owner)
    for i, l in enumerate(d.lines):
        prod = ctx.product(l.product_id)
        if l.qty is None:
            if l.price_total and prod and prod.get("price") and l.unit in {"kg", "litre"}:
                l.qty = round(l.price_total / float(prod["price"]), 3)  # "50 rupaye ki cheeni"
            else:
                return question("quantity", t(lang, "ask_qty", unit=unit_word(lang, l.unit)), d, {"type": "line_qty", "index": i}, None, owner)
        if l.unit_price is None:
            if l.price_total is not None and l.qty:
                l.unit_price = round(l.price_total / l.qty, 2)
            elif d.action == "sale":
                if prod and prod.get("price") is not None:
                    l.unit_price = float(prod["price"])
                else:
                    return question("price", t(lang, "ask_price"), d, {"type": "line_price", "index": i}, None, owner)
            else:
                l.unit_price = 0.0  # purchase cost is optional for stock in

    if d.action in {"sale", "payment"}:
        if d.customer_options and not d.customer_id:
            o = d.customer_options
            return question("choose_customer", t(lang, "choose_two", a=o[0][1], b=o[1][1]), d, {"type": "customer_choose"}, o, owner)
        if d.customer_new_name and not d.customer_id:
            return question("confirm_new_customer", t(lang, "new_customer", name=d.customer_new_name), d, {"type": "customer_new"}, YES_NO, owner)
    if d.action == "sale":
        if d.customer_id and d.payment_mode is None:
            d.payment_mode = "udhaar"
        if d.payment_mode == "udhaar" and not d.customer_id:
            return question("customer", t(lang, "ask_customer"), d, {"type": "customer"}, _top_customers(ctx), owner)
        if d.payment_mode is None:
            d.payment_mode = "cash"
        if not d.oversell_ok:
            stock = ctx.ledger.stock_map(ctx.shop_id)
            for l in d.lines:
                have = stock.get(l.product_id, 0.0) if l.product_id else None
                if have is not None and l.qty is not None and l.qty > have + 1e-9:
                    return question("confirm_oversell", t(lang, "oversell", stock=fmt_num(max(have, 0.0))), d, {"type": "oversell"}, YES_NO, owner)
    if d.action == "payment":
        if not d.customer_id:
            return question("customer", t(lang, "ask_customer"), d, {"type": "customer"}, _top_customers(ctx), owner)
        if not d.amount:
            return question("quantity", t(lang, "ask_amount"), d, {"type": "amount"}, None, owner)
    return None


def _top_customers(ctx: TurnContext) -> list[list[str]]:
    bal = ctx.ledger.balances(ctx.shop_id)
    ranked = sorted(ctx.customers, key=lambda c: -abs(bal.get(c["id"], 0.0)))
    return [[c["id"], c["name"]] for c in ranked[:4]]


def pick_option(answer: Parsed, options: list[list[str]], option_id: str | None) -> str | None:
    if option_id:
        return option_id if any(o[0] == option_id for o in options) else None
    words = [tok.norm for tok in answer.norm.tokens]
    for w in words:
        if w in ORDINALS and ORDINALS[w] < len(options):
            return options[ORDINALS[w]][0]
    nums = [tok.value for tok in answer.norm.numbers]
    if len(nums) == 1 and nums[0] in (1.0, 2.0) and int(nums[0]) <= len(options) and len(words) <= 2:
        return options[int(nums[0]) - 1][0]
    text = answer.norm.text
    if not text.strip():
        return None
    scored = sorted(((phrase_score(text, o[1]), o[0]) for o in options), reverse=True)
    # also compare each distinguishing word ("butter" vs "cheese", "aunty" vs "ji")
    for w in words:
        for o in options:
            label_words = o[1].lower().split()
            if w in label_words and sum(w in x[1].lower().split() for x in options) == 1:
                return o[0]
    if scored and scored[0][0] >= 0.75 and (len(scored) == 1 or scored[0][0] - scored[1][0] >= 0.08):
        return scored[0][1]
    return None


def apply_answer(pending: dict, answer: Parsed, ctx: TurnContext, option_id: str | None) -> tuple[Draft | None, str]:
    """Apply an answer to the pending draft. Returns (draft, outcome) where outcome is
    'filled' | 'cancelled' | 'unanswered'."""
    d = Draft.from_dict(pending["draft"])
    slot = pending["slot"]
    kind = slot["type"]
    yn = "yes" if option_id == "yes" else "no" if option_id == "no" else yes_no(answer.norm)
    nums = [tok for tok in answer.norm.numbers]
    owner = pending.get("owner", "sales")

    if kind in {"line_new", "customer_new", "oversell"}:
        if yn is None:
            return d, "unanswered"
        if yn == "no":
            if kind == "line_new":
                d.lines.pop(slot["index"])
                return (d, "filled") if d.lines else (None, "cancelled")
            return None, "cancelled"
        if kind == "line_new":
            l = d.lines[slot["index"]]
            row = ctx.bus.call(owner, "add_product", name=l.name, unit=l.unit if l.unit in {"packet", "kg", "piece", "litre"} else "packet",
                               price=l.unit_price)
            ctx.refresh()
            l.product_id, l.is_new, l.new_confirmed = row["id"], True, True
        elif kind == "customer_new":
            row = ctx.bus.call(owner, "add_customer", name=d.customer_new_name or "Grahak")
            ctx.refresh()
            d.customer_id, d.customer_name = row["id"], row["name"]
        else:
            d.oversell_ok = True
        return d, "filled"

    if yn == "no" and not nums:
        return None, "cancelled"

    if kind == "line_product":
        l = d.lines[slot["index"]]
        chosen = pick_option(answer, l.options, option_id)
        if not chosen:
            # maybe they said a different product entirely
            if answer.items and answer.items[0].product_id:
                chosen = answer.items[0].product_id
            else:
                return d, "unanswered"
        prod = ctx.product(chosen)
        if not prod:
            return d, "unanswered"
        l.product_id, l.name, l.unit, l.options = prod["id"], prod["name"], prod["unit"], []
        if l.qty is None and nums:
            l.qty, l.qty_confusable = nums[0].value, nums[0].confusable
        return d, "filled"

    if kind in {"line_qty", "line_price", "amount"}:
        if not nums:
            return d, "unanswered"
        n = nums[0]
        if kind == "line_qty":
            l = d.lines[slot["index"]]
            l.qty, l.qty_confusable = n.value, n.confusable
            if len(nums) > 1 and l.unit_price is None:  # "do, 20 rupaye"
                l.price_total, l.price_confusable = nums[1].value, nums[1].confusable
        elif kind == "line_price":
            l = d.lines[slot["index"]]
            l.unit_price, l.price_confusable = n.value, n.confusable
        else:
            d.amount, d.amount_confusable = n.value, n.confusable
        return d, "filled"

    if kind in {"customer", "customer_choose"}:
        if kind == "customer_choose":
            options = d.customer_options
        else:
            options = [[o["id"], o["label"]] for o in pending["question"]["options"]]
        if option_id:
            chosen = pick_option(answer, options or [], option_id)
            if chosen:
                c = ctx.customer(chosen)
                d.customer_id, d.customer_name, d.customer_options = c["id"], c["name"], []
                return d, "filled"
        if kind == "customer" and answer.payment_mode in {"cash", "upi"} and d.action == "sale":
            d.payment_mode = answer.payment_mode  # "nahi, cash hai"
            return d, "filled"
        if kind == "customer_choose":
            chosen = pick_option(answer, options or [], None)
            if chosen:
                c = ctx.customer(chosen)
                d.customer_id, d.customer_name, d.customer_options = c["id"], c["name"], []
                return d, "filled"
        m = answer.customer
        if m is not None and m.status == "selected" and m.best:
            d.customer_id, d.customer_name, d.customer_options = m.best.id, m.best.name, []
            return d, "filled"
        if m is not None and m.status == "ambiguous":
            d.customer_options = [[c.id, c.name] for c, _ in m.options[:2]]
            return d, "filled"
        # an unknown name: offer to add a new customer
        name_words = [tok.text for tok in answer.norm.tokens if tok.kind == "word" and tok.norm not in {"ke", "ka", "ki", "khaate", "mein", "naam", "likh", "do", "ji"}]
        name = " ".join(name_words).strip().title()
        if 2 <= len(name) <= 40:
            full = name + (" ji" if any(tok.norm == "ji" for tok in answer.norm.tokens) else "")
            cands = [Candidate(c["id"], c["name"], tuple(c.get("aliases") or ())) for c in ctx.customers]
            m2 = match(full, cands)
            if m2.status == "selected" and m2.best:
                d.customer_id, d.customer_name = m2.best.id, m2.best.name
            else:
                d.customer_new_name = full
            return d, "filled"
        return d, "unanswered"

    return d, "unanswered"
