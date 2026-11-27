"""Inventory agent: stock in, stock queries."""

from __future__ import annotations

from ..i18n import fmt_num, join_list, t, unit_word
from .actions import drafts_for, process_drafts
from .common import AgentResult, TurnContext
from .restock import restock_answer


def handle(state: dict) -> AgentResult:
    ctx: TurnContext = state["ctx"]
    p = state["parsed"]
    intent = state["intent"]
    if intent == "stock_query":
        return stock_answer(p, ctx)
    drafts = drafts_for(p, "stock_in", ctx)
    if not any(d.lines for d in drafts):
        return AgentResult("not_understood", t(ctx.lang, "ask_qty", unit=unit_word(ctx.lang, "packet")) if p.norm.numbers else t(ctx.lang, "not_understood"))
    return process_drafts(drafts, ctx)


def stock_answer(p, ctx: TurnContext) -> AgentResult:
    stock = ctx.bus.call("inventory", "get_stock")
    picked = [it for it in p.items if it.match.best is not None]
    if not picked:
        return restock_answer(ctx)
    parts = []
    for it in picked[:2]:
        prod = ctx.product(it.match.best.id)
        if prod:
            parts.append(t(ctx.lang, "stock_answer", item=prod["name"], stock=fmt_num(stock.get(prod["id"], 0.0)), unit=unit_word(ctx.lang, prod["unit"])))
    return AgentResult("answer", " ".join(parts) if parts else join_list(ctx.lang, []))
