"""MCP server exposing Kiro's tools (`uv run kiro-mcp`, stdio).

External MCP clients get the `mcp_client` role: read-only by default. Writes from outside
the voice loop would skip Kiro's read-back and confirmation, so they are only exposed when
KIRO_MCP_ALLOW_WRITES=1, and still go through the same validation and audit log.
"""

from __future__ import annotations

import os
from typing import Literal

from mcp.server.mcpserver import MCPServer

from ..config import settings
from ..db.seed import seed
from ..db.store import Ledger
from .bus import ToolBus
from .registry import ALLOWLIST, READ_TOOLS

server = MCPServer(name="kiro", instructions="Bookkeeping tools for one kirana shop: stock, sales, udhaar, corrections.")
_ledger = Ledger(settings.database_url)
seed(_ledger)
_bus = ToolBus(_ledger, settings.shop_id)

if os.environ.get("KIRO_MCP_ALLOW_WRITES") == "1":
    ALLOWLIST["mcp_client"] = set(READ_TOOLS) | {"add_stock", "record_sale", "record_payment", "amend_entry", "undo_entry"}


def _call(name: str, **kwargs):
    return _bus.call("mcp_client", name, **{k: v for k, v in kwargs.items() if v is not None})


@server.tool(description="Current stock per product, or for one product id.")
def get_stock(product_id: str | None = None) -> dict:
    return _call("get_stock", product_id=product_id)


@server.tool(description="Find products by spoken name (aliases and sound-alikes).")
def search_products(query: str) -> list[dict]:
    return _call("search_products", query=query)


@server.tool(description="Products at or below their low-stock threshold.")
def low_stock() -> list[dict]:
    return _call("low_stock")


@server.tool(description="Udhaar (credit) balances per customer.")
def get_balances(customer_id: str | None = None) -> dict:
    return _call("get_balances", customer_id=customer_id)


@server.tool(description="Sales summary for today (0) or N days back.")
def sales_summary(days_back: int = 0) -> dict:
    return _call("sales_summary", days_back=days_back)


@server.tool(description="Ledger entries for the last N days.")
def list_entries(days: int = 1, types: list[Literal["opening", "stock_in", "sale", "payment", "void"]] | None = None) -> list[dict]:
    rows = _call("list_entries", days=days, types=types)
    return [{**r, "created_at": r["created_at"].isoformat()} for r in rows]


@server.tool(description="Record a sale (requires KIRO_MCP_ALLOW_WRITES=1).")
def record_sale(lines: list[dict], payment_mode: Literal["cash", "upi", "udhaar"], customer_id: str | None = None) -> dict:
    row = _call("record_sale", lines=lines, payment_mode=payment_mode, customer_id=customer_id, source="manual")
    return {**row, "created_at": row["created_at"].isoformat()}


@server.tool(description="Record stock received (requires KIRO_MCP_ALLOW_WRITES=1).")
def add_stock(lines: list[dict]) -> dict:
    row = _call("add_stock", lines=lines, source="manual")
    return {**row, "created_at": row["created_at"].isoformat()}


def run() -> None:
    server.run("stdio")


if __name__ == "__main__":
    run()
