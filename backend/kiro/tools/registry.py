"""Kiro's tool surface. One definition per tool, used by:
  * the specialist agents (through ToolBus, which enforces per-agent allowlists), and
  * the MCP server (tools/mcp_server.py), so any MCP client can query the shop.

Every argument model is strict (extra fields rejected) and bounded.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Literal

from pydantic import BaseModel, ConfigDict, Field

from ..db.store import Ledger, LineSpec, day_start


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Line(_Args):
    product_id: str = Field(max_length=64)
    qty: float = Field(gt=0, le=10000)
    unit_price: float = Field(ge=0, le=100000)


class GetStock(_Args):
    product_id: str | None = Field(default=None, max_length=64)


class SearchProducts(_Args):
    query: str = Field(min_length=1, max_length=80)


class AddStock(_Args):
    lines: list[Line] = Field(min_length=1, max_length=20)
    source: Literal["command", "counter", "manual", "offline"] = "command"
    utterance_id: str | None = None


class RecordSale(_Args):
    lines: list[Line] = Field(min_length=1, max_length=20)
    payment_mode: Literal["cash", "upi", "udhaar"]
    customer_id: str | None = Field(default=None, max_length=64)
    source: Literal["command", "counter", "manual", "offline"] = "command"
    utterance_id: str | None = None


class RecordPayment(_Args):
    customer_id: str = Field(max_length=64)
    amount: float = Field(gt=0, le=200000)
    source: Literal["command", "counter", "manual", "offline"] = "command"
    utterance_id: str | None = None


class AddProduct(_Args):
    name: str = Field(min_length=2, max_length=60)
    unit: Literal["packet", "kg", "piece", "litre"] = "packet"
    price: float | None = Field(default=None, ge=0, le=100000)


class AddCustomer(_Args):
    name: str = Field(min_length=2, max_length=60)


class ListEntries(_Args):
    days: int = Field(default=1, ge=1, le=90)
    types: list[Literal["opening", "stock_in", "sale", "payment", "void"]] | None = None
    include_inactive: bool = False


class AmendEntry(_Args):
    entry_id: str = Field(max_length=64)
    lines: list[Line] | None = Field(default=None, max_length=20)
    total: float | None = Field(default=None, gt=0, le=500000)
    source: Literal["command", "counter", "manual", "offline"] = "command"
    utterance_id: str | None = None


class UndoEntry(_Args):
    entry_id: str = Field(max_length=64)
    source: Literal["command", "counter", "manual", "offline"] = "command"
    utterance_id: str | None = None


class GetBalances(_Args):
    customer_id: str | None = Field(default=None, max_length=64)


class Empty(_Args):
    pass


class SalesSummary(_Args):
    days_back: int = Field(default=0, ge=0, le=30)


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    args: type[_Args]
    fn: Callable[[Ledger, str, Any], Any]
    writes: bool


def _lines(lines: list[Line]) -> list[LineSpec]:
    return [LineSpec(l.product_id, l.qty, l.unit_price) for l in lines]


def _get_stock(ledger: Ledger, shop: str, a: GetStock):
    stock = ledger.stock_map(shop)
    if a.product_id:
        return {"product_id": a.product_id, "stock": stock.get(a.product_id, 0.0)}
    return stock


def _search_products(ledger: Ledger, shop: str, a: SearchProducts):
    from ..nlu.matcher import rank
    from ..nlu.parser import candidates_from

    return [{"id": c.id, "name": c.name, "score": round(s, 3)} for c, s in rank(a.query, candidates_from(ledger.products(shop)))[:5]]


def _low_stock(ledger: Ledger, shop: str, _a: Empty):
    stock = ledger.stock_map(shop)
    out = []
    for p in ledger.products(shop):
        have = stock.get(p["id"], 0.0)
        if have <= p["low_stock_threshold"]:
            out.append({
                "product_id": p["id"], "name": p["name"], "unit": p["unit"], "stock": have,
                "threshold": p["low_stock_threshold"],
                "suggested_qty": max(p["low_stock_threshold"] * 3 - have, p["low_stock_threshold"]),
            })
    return sorted(out, key=lambda r: r["stock"] - r["threshold"])


def _balances(ledger: Ledger, shop: str, a: GetBalances):
    bal = ledger.balances(shop)
    if a.customer_id:
        return {"customer_id": a.customer_id, "balance": round(bal.get(a.customer_id, 0.0), 2)}
    return {k: round(v, 2) for k, v in bal.items() if abs(v) > 0.009}


def _sales_summary(ledger: Ledger, shop: str, a: SalesSummary):
    since = day_start(a.days_back)
    until = day_start(a.days_back - 1) if a.days_back > 0 else None
    rows = [r for r in ledger.entries(shop, since=since, types=["sale", "payment"]) if until is None or r["created_at"] < until]
    sales = [r for r in rows if r["type"] == "sale"]
    return {
        "sales_total": round(sum(r["total"] for r in sales), 2),
        "bills": len(sales),
        "cash": round(sum(r["total"] for r in sales if r["payment_mode"] == "cash"), 2),
        "upi": round(sum(r["total"] for r in sales if r["payment_mode"] == "upi"), 2),
        "udhaar_given": round(sum(r["total"] for r in sales if r["payment_mode"] == "udhaar"), 2),
        "payments_received": round(sum(r["total"] for r in rows if r["type"] == "payment"), 2),
    }


TOOLS: dict[str, Tool] = {
    t.name: t
    for t in [
        Tool("get_stock", "Current stock per product (derived from entries).", GetStock, _get_stock, False),
        Tool("search_products", "Fuzzy/phonetic product search.", SearchProducts, _search_products, False),
        Tool("low_stock", "Products at or below their low-stock threshold, with a suggested order qty.", Empty, _low_stock, False),
        Tool("get_balances", "Udhaar balances per customer (derived from entries).", GetBalances, _balances, False),
        Tool("sales_summary", "Sales, bills, udhaar given and payments for a day.", SalesSummary, _sales_summary, False),
        Tool("list_entries", "Ledger entries for the last N days.", ListEntries,
             lambda l, s, a: l.entries(s, since=day_start(a.days - 1), types=a.types, include_inactive=a.include_inactive), False),
        Tool("add_stock", "Append a stock_in entry.", AddStock,
             lambda l, s, a: l.record_entry(s, "stock_in", _lines(a.lines), source=a.source, utterance_id=a.utterance_id), True),
        Tool("record_sale", "Append a sale entry (cash, UPI or udhaar).", RecordSale,
             lambda l, s, a: l.record_entry(s, "sale", _lines(a.lines), customer_id=a.customer_id, payment_mode=a.payment_mode,
                                            source=a.source, utterance_id=a.utterance_id), True),
        Tool("record_payment", "Append a payment entry against a customer's udhaar.", RecordPayment,
             lambda l, s, a: l.record_entry(s, "payment", [], customer_id=a.customer_id, payment_mode="cash", total=a.amount,
                                            source=a.source, utterance_id=a.utterance_id), True),
        Tool("amend_entry", "Correct an entry: inserts a replacement linked to the original and supersedes it.", AmendEntry,
             lambda l, s, a: l.amend_entry(s, a.entry_id, _lines(a.lines) if a.lines else None, total=a.total,
                                           source=a.source, utterance_id=a.utterance_id), True),
        Tool("undo_entry", "Undo an entry: inserts a void marker and marks the original voided.", UndoEntry,
             lambda l, s, a: l.void_entry(s, a.entry_id, source=a.source, utterance_id=a.utterance_id), True),
        Tool("add_product", "Add a new product to the catalogue.", AddProduct,
             lambda l, s, a: l.add_product(s, a.name, a.unit, a.price, aliases=[a.name.lower()]), True),
        Tool("add_customer", "Add a new customer.", AddCustomer,
             lambda l, s, a: l.add_customer(s, a.name, aliases=[a.name.lower()]), True),
    ]
}

READ_TOOLS = {n for n, t in TOOLS.items() if not t.writes}

# Least privilege: what each agent may call.
ALLOWLIST: dict[str, set[str]] = {
    "inventory": {"get_stock", "search_products", "add_stock", "add_product"},
    "sales": {"get_stock", "search_products", "get_balances", "sales_summary", "record_sale", "record_payment", "add_product", "add_customer"},
    "correction": {"list_entries", "amend_entry", "undo_entry", "get_stock", "get_balances"},
    "restock": {"low_stock", "get_stock"},
    "summary": {"sales_summary", "low_stock", "get_balances", "list_entries"},
    "query": READ_TOOLS,
    "manual": {"add_stock", "record_sale", "record_payment"},
    "mcp_client": set(READ_TOOLS),
}
