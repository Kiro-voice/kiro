"""Ledger: the only code that writes to the database.

Everything that changes stock or udhaar goes through `record_entry`, `amend_entry` or
`void_entry`, each of which *inserts* rows. The single permitted UPDATE marks an old
entry `superseded`/`voided` so reads stay cheap; the original row is never edited.
"""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from typing import Any, Iterable
from zoneinfo import ZoneInfo

from sqlalchemy import Engine, and_, create_engine, func, insert, select, update
from sqlalchemy.pool import StaticPool

from .schema import (
    audit_log,
    check_items,
    customers,
    entries,
    entry_items,
    metadata,
    products,
    shops,
    utterances,
)

IST = ZoneInfo("Asia/Kolkata")
STOCK_SIGN = {"opening": 1, "stock_in": 1, "sale": -1}
ENTRY_TYPES = {"opening", "stock_in", "sale", "payment", "void"}
PAYMENT_MODES = {"cash", "upi", "udhaar"}


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(ts: datetime) -> datetime:
    return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)


def time_label(ts: datetime) -> str:
    return _aware(ts).astimezone(IST).strftime("%H:%M")


def day_start(days_back: int = 0) -> datetime:
    local_midnight = datetime.combine(datetime.now(IST).date(), time.min, tzinfo=IST)
    return (local_midnight - timedelta(days=days_back)).astimezone(timezone.utc)


class LedgerError(ValueError):
    """Raised when a write would break a ledger invariant."""


@dataclass
class LineSpec:
    product_id: str
    qty: float
    unit_price: float
    unit: str | None = None


class Ledger:
    def __init__(self, database_url: str):
        kwargs: dict[str, Any] = {"future": True}
        if database_url.startswith("sqlite"):
            kwargs["connect_args"] = {"check_same_thread": False}
            if ":memory:" in database_url:
                kwargs["poolclass"] = StaticPool
        self.engine: Engine = create_engine(database_url, **kwargs)
        self._lock = threading.RLock()
        self.listeners: list[Any] = []  # callables notified after each write

    # ------------------------------------------------------------------ setup
    def create_all(self) -> None:
        metadata.create_all(self.engine)

    def _notify(self, shop_id: str) -> None:
        for fn in list(self.listeners):
            try:
                fn(shop_id)
            except Exception:  # listeners must never break a write
                pass

    # ------------------------------------------------------------------ shops
    def ensure_shop(self, shop_id: str, name: str, language: str = "hinglish") -> dict:
        with self.engine.begin() as c:
            row = c.execute(select(shops).where(shops.c.id == shop_id)).mappings().first()
            if row:
                return dict(row)
            c.execute(insert(shops).values(id=shop_id, name=name, language=language, created_at=now()))
        return self.shop(shop_id)

    def shop(self, shop_id: str) -> dict:
        with self.engine.connect() as c:
            row = c.execute(select(shops).where(shops.c.id == shop_id)).mappings().first()
        if not row:
            raise LedgerError(f"unknown shop {shop_id}")
        return dict(row)

    def update_shop(self, shop_id: str, **fields: Any) -> dict:
        allowed = {k: v for k, v in fields.items() if k in {"name", "language"} and v}
        if allowed:
            with self._lock, self.engine.begin() as c:
                c.execute(update(shops).where(shops.c.id == shop_id).values(**allowed))
            self._notify(shop_id)
        return self.shop(shop_id)

    # ------------------------------------------------------------- catalogue
    def products(self, shop_id: str) -> list[dict]:
        with self.engine.connect() as c:
            rows = c.execute(
                select(products).where(products.c.shop_id == shop_id).order_by(products.c.name)
            ).mappings()
            return [dict(r) for r in rows]

    def product(self, shop_id: str, product_id: str) -> dict | None:
        with self.engine.connect() as c:
            row = c.execute(
                select(products).where(and_(products.c.shop_id == shop_id, products.c.id == product_id))
            ).mappings().first()
        return dict(row) if row else None

    def add_product(
        self,
        shop_id: str,
        name: str,
        unit: str = "packet",
        price: float | None = None,
        aliases: Iterable[str] = (),
        low_stock_threshold: float = 5,
        product_id: str | None = None,
    ) -> dict:
        pid = product_id or new_id("prd")
        with self._lock, self.engine.begin() as c:
            c.execute(
                insert(products).values(
                    id=pid,
                    shop_id=shop_id,
                    name=name.strip()[:200],
                    aliases=[a.strip().lower() for a in aliases if a.strip()],
                    unit=unit,
                    price=price,
                    low_stock_threshold=low_stock_threshold,
                    created_at=now(),
                )
            )
        self._notify(shop_id)
        return self.product(shop_id, pid)  # type: ignore[return-value]

    def customers(self, shop_id: str) -> list[dict]:
        with self.engine.connect() as c:
            rows = c.execute(
                select(customers).where(customers.c.shop_id == shop_id).order_by(customers.c.name)
            ).mappings()
            return [dict(r) for r in rows]

    def customer(self, shop_id: str, customer_id: str) -> dict | None:
        with self.engine.connect() as c:
            row = c.execute(
                select(customers).where(and_(customers.c.shop_id == shop_id, customers.c.id == customer_id))
            ).mappings().first()
        return dict(row) if row else None

    def add_customer(
        self, shop_id: str, name: str, aliases: Iterable[str] = (), phone: str | None = None,
        customer_id: str | None = None,
    ) -> dict:
        cid = customer_id or new_id("cus")
        with self._lock, self.engine.begin() as c:
            c.execute(
                insert(customers).values(
                    id=cid, shop_id=shop_id, name=name.strip()[:200],
                    aliases=[a.strip().lower() for a in aliases if a.strip()],
                    phone=phone, created_at=now(),
                )
            )
        self._notify(shop_id)
        return self.customer(shop_id, cid)  # type: ignore[return-value]

    # ------------------------------------------------------- derived balances
    def stock_map(self, shop_id: str) -> dict[str, float]:
        with self.engine.connect() as c:
            rows = c.execute(
                select(entries.c.type, entry_items.c.product_id, func.sum(entry_items.c.qty))
                .select_from(entry_items.join(entries, entries.c.id == entry_items.c.entry_id))
                .where(and_(entries.c.shop_id == shop_id, entries.c.status == "active"))
                .group_by(entries.c.type, entry_items.c.product_id)
            ).all()
        stock: dict[str, float] = {}
        for etype, pid, qty in rows:
            stock[pid] = stock.get(pid, 0.0) + STOCK_SIGN.get(etype, 0) * float(qty or 0)
        return stock

    def balances(self, shop_id: str) -> dict[str, float]:
        with self.engine.connect() as c:
            rows = c.execute(
                select(entries.c.customer_id, entries.c.type, entries.c.payment_mode, func.sum(entries.c.total))
                .where(
                    and_(
                        entries.c.shop_id == shop_id,
                        entries.c.status == "active",
                        entries.c.customer_id.is_not(None),
                    )
                )
                .group_by(entries.c.customer_id, entries.c.type, entries.c.payment_mode)
            ).all()
        bal: dict[str, float] = {}
        for cid, etype, mode, total in rows:
            if etype == "sale" and mode == "udhaar":
                bal[cid] = bal.get(cid, 0.0) + float(total or 0)
            elif etype == "payment":
                bal[cid] = bal.get(cid, 0.0) - float(total or 0)
        return bal

    # ----------------------------------------------------------------- writes
    def record_entry(
        self,
        shop_id: str,
        type: str,
        lines: list[LineSpec] | None = None,
        customer_id: str | None = None,
        payment_mode: str | None = None,
        total: float | None = None,
        source: str = "command",
        utterance_id: str | None = None,
        amends_entry_id: str | None = None,
        created_at: datetime | None = None,
    ) -> dict:
        lines = lines or []
        self._validate(shop_id, type, lines, customer_id, payment_mode, total)
        eid = new_id("ent")
        computed = round(sum(l.qty * l.unit_price for l in lines), 2)
        entry_total = round(float(total), 2) if total is not None else computed
        with self._lock, self.engine.begin() as c:
            c.execute(
                insert(entries).values(
                    id=eid, shop_id=shop_id, type=type, status="active",
                    payment_mode=payment_mode, customer_id=customer_id, total=entry_total,
                    amends_entry_id=amends_entry_id, source=source, utterance_id=utterance_id,
                    created_at=created_at or now(),
                )
            )
            for l in lines:
                prod = c.execute(select(products.c.unit).where(products.c.id == l.product_id)).first()
                c.execute(
                    insert(entry_items).values(
                        id=new_id("itm"), entry_id=eid, product_id=l.product_id, qty=float(l.qty),
                        unit=l.unit or (prod[0] if prod else "packet"),
                        unit_price=float(l.unit_price), line_total=round(l.qty * l.unit_price, 2),
                    )
                )
        self._notify(shop_id)
        return self.entry(shop_id, eid)  # type: ignore[return-value]

    def _validate(self, shop_id, type, lines, customer_id, payment_mode, total) -> None:
        if type not in ENTRY_TYPES:
            raise LedgerError(f"bad entry type {type}")
        if payment_mode is not None and payment_mode not in PAYMENT_MODES:
            raise LedgerError(f"bad payment mode {payment_mode}")
        if type in {"opening", "stock_in", "sale"} and not lines:
            raise LedgerError(f"{type} needs at least one item")
        if type == "payment" and (not customer_id or not total or total <= 0):
            raise LedgerError("payment needs a customer and a positive amount")
        if payment_mode == "udhaar" and not customer_id:
            raise LedgerError("udhaar needs a customer")
        for l in lines:
            if l.qty <= 0 or l.qty > 100000:
                raise LedgerError(f"bad quantity {l.qty}")
            if l.unit_price < 0 or l.unit_price > 1_000_000:
                raise LedgerError(f"bad price {l.unit_price}")
            if not self.product(shop_id, l.product_id):
                raise LedgerError(f"unknown product {l.product_id}")
        if customer_id and not self.customer(shop_id, customer_id):
            raise LedgerError(f"unknown customer {customer_id}")

    def _retire(self, shop_id: str, entry_id: str, status: str) -> dict:
        old = self.entry(shop_id, entry_id)
        if not old:
            raise LedgerError("entry not found")
        if old["status"] != "active":
            raise LedgerError(f"entry already {old['status']}")
        if old["type"] == "void":
            raise LedgerError("cannot amend an undo marker")
        with self._lock, self.engine.begin() as c:
            res = c.execute(
                update(entries)
                .where(and_(entries.c.id == entry_id, entries.c.status == "active"))
                .values(status=status)
            )
            if res.rowcount != 1:
                raise LedgerError("entry changed concurrently")
        return old

    def amend_entry(
        self,
        shop_id: str,
        entry_id: str,
        lines: list[LineSpec] | None = None,
        customer_id: str | None = None,
        payment_mode: str | None = None,
        total: float | None = None,
        source: str = "command",
        utterance_id: str | None = None,
    ) -> dict:
        """Insert a replacement entry linked to `entry_id` and supersede the original."""
        old = self.entry(shop_id, entry_id)
        if not old:
            raise LedgerError("entry not found")
        new_lines = lines if lines is not None else [
            LineSpec(i["product_id"], i["qty"], i["unit_price"], i["unit"]) for i in old["items"]
        ]
        self._validate(
            shop_id, old["type"], new_lines, customer_id or old["customer_id"],
            payment_mode or old["payment_mode"], total if total is not None else old["total"],
        )
        self._retire(shop_id, entry_id, "superseded")
        return self.record_entry(
            shop_id, old["type"], new_lines,
            customer_id=customer_id or old["customer_id"],
            payment_mode=payment_mode or old["payment_mode"],
            total=(total if total is not None else old["total"]) if old["type"] == "payment" else total,
            source=source, utterance_id=utterance_id, amends_entry_id=entry_id,
        )

    def void_entry(self, shop_id: str, entry_id: str, source: str = "command", utterance_id: str | None = None) -> dict:
        """Undo: insert a `void` marker entry and mark the original voided."""
        old = self._retire(shop_id, entry_id, "voided")
        eid = new_id("ent")
        with self._lock, self.engine.begin() as c:
            c.execute(
                insert(entries).values(
                    id=eid, shop_id=shop_id, type="void", status="active", payment_mode=None,
                    customer_id=old["customer_id"], total=0, amends_entry_id=entry_id,
                    source=source, utterance_id=utterance_id, created_at=now(),
                )
            )
        self._notify(shop_id)
        return self.entry(shop_id, eid)  # type: ignore[return-value]

    # ------------------------------------------------------------------ reads
    def entry(self, shop_id: str, entry_id: str) -> dict | None:
        found = self.entries(shop_id, ids=[entry_id], include_inactive=True, since=None)
        return found[0] if found else None

    def entries(
        self,
        shop_id: str,
        since: datetime | None = None,
        types: Iterable[str] | None = None,
        include_inactive: bool = False,
        ids: list[str] | None = None,
        customer_id: str | None = None,
        limit: int = 500,
    ) -> list[dict]:
        cond = [entries.c.shop_id == shop_id]
        if since is not None:
            cond.append(entries.c.created_at >= since)
        if types:
            cond.append(entries.c.type.in_(list(types)))
        if not include_inactive:
            cond.append(entries.c.status == "active")
        if ids:
            cond.append(entries.c.id.in_(ids))
        if customer_id:
            cond.append(entries.c.customer_id == customer_id)
        with self.engine.connect() as c:
            rows = [
                dict(r)
                for r in c.execute(
                    select(entries).where(and_(*cond)).order_by(entries.c.created_at.desc()).limit(limit)
                ).mappings()
            ]
            if not rows:
                return []
            items = c.execute(
                select(entry_items, products.c.name)
                .select_from(entry_items.join(products, products.c.id == entry_items.c.product_id))
                .where(entry_items.c.entry_id.in_([r["id"] for r in rows]))
            ).mappings().all()
            cust_ids = {r["customer_id"] for r in rows if r["customer_id"]}
            names = (
                dict(c.execute(select(customers.c.id, customers.c.name).where(customers.c.id.in_(cust_ids))).all())
                if cust_ids else {}
            )
        by_entry: dict[str, list[dict]] = {}
        for it in items:
            by_entry.setdefault(it["entry_id"], []).append(
                {
                    "product_id": it["product_id"], "name": it["name"], "qty": it["qty"],
                    "unit": it["unit"], "unit_price": it["unit_price"], "line_total": it["line_total"],
                }
            )
        for r in rows:
            r["created_at"] = _aware(r["created_at"])
            r["items"] = by_entry.get(r["id"], [])
            r["customer_name"] = names.get(r["customer_id"]) if r["customer_id"] else None
        return rows

    def last_active_entry(self, shop_id: str, since: datetime | None = None) -> dict | None:
        rows = self.entries(shop_id, since=since, types=["stock_in", "sale", "payment"], limit=1)
        return rows[0] if rows else None

    # ------------------------------------------------------------- utterances
    def log_utterance(self, shop_id: str, **fields: Any) -> str:
        uid = new_id("utt")
        values = {
            "id": uid, "shop_id": shop_id, "mode": fields.get("mode", "command"),
            "trigger": fields.get("trigger"), "speaker": fields.get("speaker"),
            "transcript": (fields.get("transcript") or "")[:2000],
            "normalized": (fields.get("normalized") or "")[:2000],
            "confidence": float(fields.get("confidence") or 0), "intent": fields.get("intent"),
            "outcome": fields.get("outcome"), "created_at": now(),
        }
        with self.engine.begin() as c:
            c.execute(insert(utterances).values(**values))
        return uid

    def set_utterance_outcome(self, utterance_id: str, intent: str | None, outcome: str) -> None:
        # utterances are a log, not the ledger: annotating the routing result is allowed.
        with self.engine.begin() as c:
            c.execute(update(utterances).where(utterances.c.id == utterance_id).values(intent=intent, outcome=outcome))

    # ------------------------------------------------------------- check tray
    def add_check(self, shop_id: str, transcript: str, reason: str, card: dict | None) -> dict:
        cid = new_id("chk")
        with self.engine.begin() as c:
            c.execute(
                insert(check_items).values(
                    id=cid, shop_id=shop_id, transcript=transcript[:2000], reason=reason[:200],
                    card=card, status="open", created_at=now(),
                )
            )
        self._notify(shop_id)
        return self.check(shop_id, cid)  # type: ignore[return-value]

    def check(self, shop_id: str, check_id: str) -> dict | None:
        with self.engine.connect() as c:
            row = c.execute(
                select(check_items).where(and_(check_items.c.shop_id == shop_id, check_items.c.id == check_id))
            ).mappings().first()
        return dict(row) if row else None

    def open_checks(self, shop_id: str) -> list[dict]:
        with self.engine.connect() as c:
            rows = c.execute(
                select(check_items)
                .where(and_(check_items.c.shop_id == shop_id, check_items.c.status == "open"))
                .order_by(check_items.c.created_at.desc())
            ).mappings()
            return [dict(r) for r in rows]

    def resolve_check(self, shop_id: str, check_id: str, status: str) -> None:
        with self.engine.begin() as c:
            c.execute(
                update(check_items)
                .where(and_(check_items.c.shop_id == shop_id, check_items.c.id == check_id))
                .values(status=status)
            )
        self._notify(shop_id)

    # ------------------------------------------------------------------ audit
    def audit(self, shop_id: str, actor: str, tool: str, args: dict | None, ok: bool, detail: str = "") -> None:
        with self.engine.begin() as c:
            c.execute(
                insert(audit_log).values(
                    id=new_id("aud"), shop_id=shop_id, actor=actor, tool=tool, args=args,
                    ok="true" if ok else "false", detail=detail[:1000], created_at=now(),
                )
            )
