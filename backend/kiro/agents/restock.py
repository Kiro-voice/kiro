"""Restock agent: the live low-stock list."""

from __future__ import annotations

from ..i18n import join_list, t
from .common import AgentResult, TurnContext


def restock_answer(ctx: TurnContext) -> AgentResult:
    low = ctx.bus.call("restock", "low_stock")
    if not low:
        return AgentResult("answer", t(ctx.lang, "restock_none"))
    names = [r["name"].split()[0] if len(r["name"]) > 12 else r["name"] for r in low[:3]]
    if len(low) > 3:
        names.append(f"{len(low) - 3} aur")
    return AgentResult("answer", t(ctx.lang, "restock_list", list=join_list(ctx.lang, names)))


def handle(state: dict) -> AgentResult:
    return restock_answer(state["ctx"])
