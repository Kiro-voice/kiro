"""Portable schema (SQLite for local dev, Postgres/Supabase in production).

The Supabase migration in ../../supabase/migrations mirrors this and adds RLS and
append-only triggers. Invariants (enforced in code here, and by triggers in Postgres):

* `entries` and `entry_items` are append-only. The only permitted UPDATE is an entry's
  status moving from `active` to `superseded` (a correction) or `voided` (an undo).
* Product stock and customer udhaar balances are never stored; they are derived from
  active entries, so they can only change through entries.
* `utterances` stores text and confidence, never audio.
"""

from __future__ import annotations

from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    MetaData,
    String,
    Table,
    Text,
)

metadata = MetaData()

shops = Table(
    "shops",
    metadata,
    Column("id", String(64), primary_key=True),
    Column("name", String(200), nullable=False),
    Column("language", String(20), nullable=False, default="hinglish"),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

products = Table(
    "products",
    metadata,
    Column("id", String(64), primary_key=True),
    Column("shop_id", String(64), ForeignKey("shops.id"), nullable=False),
    Column("name", String(200), nullable=False),
    Column("aliases", JSON, nullable=False, default=list),
    Column("unit", String(20), nullable=False, default="packet"),
    Column("price", Float, nullable=True),  # catalogue selling price per unit
    Column("low_stock_threshold", Float, nullable=False, default=5),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

customers = Table(
    "customers",
    metadata,
    Column("id", String(64), primary_key=True),
    Column("shop_id", String(64), ForeignKey("shops.id"), nullable=False),
    Column("name", String(200), nullable=False),
    Column("aliases", JSON, nullable=False, default=list),
    Column("phone", String(20), nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

utterances = Table(
    "utterances",
    metadata,
    Column("id", String(64), primary_key=True),
    Column("shop_id", String(64), ForeignKey("shops.id"), nullable=False),
    Column("mode", String(16), nullable=False),
    Column("trigger", String(16), nullable=True),
    Column("speaker", String(16), nullable=True),
    Column("transcript", Text, nullable=False),
    Column("normalized", Text, nullable=True),
    Column("confidence", Float, nullable=False),
    Column("intent", String(40), nullable=True),
    Column("outcome", String(40), nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

entries = Table(
    "entries",
    metadata,
    Column("id", String(64), primary_key=True),
    Column("shop_id", String(64), ForeignKey("shops.id"), nullable=False),
    # opening | stock_in | sale | payment | void
    Column("type", String(16), nullable=False),
    # active | superseded | voided
    Column("status", String(16), nullable=False, default="active"),
    Column("payment_mode", String(16), nullable=True),  # cash | upi | udhaar
    Column("customer_id", String(64), ForeignKey("customers.id"), nullable=True),
    Column("total", Float, nullable=False, default=0),
    Column("amends_entry_id", String(64), ForeignKey("entries.id"), nullable=True),
    Column("source", String(16), nullable=False, default="command"),
    Column("utterance_id", String(64), ForeignKey("utterances.id"), nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
)
Index("ix_entries_shop_created", entries.c.shop_id, entries.c.created_at)

entry_items = Table(
    "entry_items",
    metadata,
    Column("id", String(64), primary_key=True),
    Column("entry_id", String(64), ForeignKey("entries.id"), nullable=False),
    Column("product_id", String(64), ForeignKey("products.id"), nullable=False),
    Column("qty", Float, nullable=False),
    Column("unit", String(20), nullable=False),
    Column("unit_price", Float, nullable=False, default=0),
    Column("line_total", Float, nullable=False, default=0),
)
Index("ix_entry_items_entry", entry_items.c.entry_id)

check_items = Table(
    "check_items",
    metadata,
    Column("id", String(64), primary_key=True),
    Column("shop_id", String(64), ForeignKey("shops.id"), nullable=False),
    Column("transcript", Text, nullable=False),
    Column("reason", String(200), nullable=False),
    Column("card", JSON, nullable=True),
    Column("status", String(16), nullable=False, default="open"),  # open|approved|dismissed
    Column("created_at", DateTime(timezone=True), nullable=False),
)

audit_log = Table(
    "audit_log",
    metadata,
    Column("id", String(64), primary_key=True),
    Column("shop_id", String(64), nullable=False),
    Column("actor", String(40), nullable=False),
    Column("tool", String(60), nullable=False),
    Column("args", JSON, nullable=True),
    Column("ok", String(5), nullable=False),
    Column("detail", Text, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
)
