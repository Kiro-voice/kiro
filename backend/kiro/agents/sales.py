"""Sales agent: cash / UPI / udhaar sales, payments, and money questions."""

from __future__ import annotations

from ..i18n import fmt_num, join_list, t
from .actions import drafts_for, process_drafts
from .common import AgentResult, TurnContext


def handle(state: dict) -> AgentResult:
    ctx: TurnContext = state["ctx"]
    p = state["parsed"]
    intent = state["intent"]
    if intent == "udhaar_query":
        return udhaar_answer(p, ctx)
    if intent == "sales_query":
        s = ctx.bus.call("sales", "sales_summary", days_back=0)
        return AgentResult("answer", t(ctx.lang, "sales_today", total=fmt_num(s["sales_total"]), count=s["bills"]))
    if intent == "price_query":
        return price_answer(p, ctx)
    drafts = drafts_for(p, intent, ctx)
    if intent == "sale" and not any(d.lines for d in drafts):
        return AgentResult("not_understood", t(ctx.lang, "not_understood"))
    return process_drafts(drafts, ctx)


def udhaar_answer(p, ctx: TurnContext) -> AgentResult:
    if p.customer is not None and p.customer.status == "selected" and p.customer.best:
        bal = ctx.bus.call("sales", "get_balances", customer_id=p.customer.best.id)["balance"]
        return AgentResult("answer", t(ctx.lang, "customer_balance", customer=p.customer.best.name, amount=fmt_num(bal)))
    if p.customer is not None and p.customer.status == "ambiguous":
        o = p.customer.options
        return AgentResult("answer", t(ctx.lang, "choose_two", a=o[0][0].name, b=o[1][0].name))
    balances = ctx.bus.call("sales", "get_balances")
    names = {c["id"]: c["name"] for c in ctx.customers}
    due = sorted(((names.get(k, k), v) for k, v in balances.items() if v > 0), key=lambda x: -x[1])
    if not due:
        return AgentResult("answer", t(ctx.lang, "udhaar_none"))
    parts = [f"{n} {fmt_num(v)}" for n, v in due[:3]]
    return AgentResult("answer", t(ctx.lang, "udhaar_list", list=join_list(ctx.lang, parts)))


def price_answer(p, ctx: TurnContext) -> AgentResult:
    """A price-only question never creates a sale."""
    for it in p.items:
        if it.match.best is not None:
            prod = ctx.product(it.match.best.id)
            if prod and prod.get("price") is not None:
                return AgentResult("answer", t(ctx.lang, "price_answer", item=prod["name"], price=fmt_num(prod["price"])))
    if p.unknown_phrases:
        return AgentResult("answer", t(ctx.lang, "unknown_item", item=p.unknown_phrases[0].title()))
    return AgentResult("not_understood", t(ctx.lang, "not_understood"))
