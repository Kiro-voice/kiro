"""Summary agent: the morning briefing (yesterday's sales, udhaar outstanding, low stock)."""

from __future__ import annotations

from ..i18n import fmt_num, join_list, t
from .common import AgentResult, TurnContext


def briefing(ctx: TurnContext) -> dict:
    y = ctx.bus.call("summary", "sales_summary", days_back=1)
    today = ctx.bus.call("summary", "sales_summary", days_back=0)
    balances = ctx.bus.call("summary", "get_balances")
    low = ctx.bus.call("summary", "low_stock")
    udhaar = round(sum(v for v in balances.values() if v > 0), 2)
    low_names = [r["name"].split()[0] for r in low[:3]]
    key = "summary" if low_names else "summary_ok"
    speak = t(ctx.lang, key, sales=fmt_num(y["sales_total"]), udhaar=fmt_num(udhaar), low=join_list(ctx.lang, low_names))
    names = {c["id"]: c["name"] for c in ctx.customers}
    top = sorted(((names.get(k, k), v) for k, v in balances.items() if v > 0), key=lambda x: -x[1])[:3]
    lines = [
        f"Kal ki bikri: ₹{fmt_num(y['sales_total'])} ({y['bills']} bill · cash ₹{fmt_num(y['cash'])} · UPI ₹{fmt_num(y['upi'])} · udhaar ₹{fmt_num(y['udhaar_given'])})",
        f"Aaj ab tak: ₹{fmt_num(today['sales_total'])} ({today['bills']} bill)",
        f"Udhaar baaki: ₹{fmt_num(udhaar)}" + (" — " + ", ".join(f"{n} ₹{fmt_num(v)}" for n, v in top) if top else ""),
        "Kam stock: " + (", ".join(f"{r['name']} ({fmt_num(r['stock'])})" for r in low[:6]) if low else "kuch nahi"),
    ]
    return {"speak": speak, "lines": lines}


def handle(state: dict) -> AgentResult:
    return AgentResult("answer", briefing(state["ctx"])["speak"])
