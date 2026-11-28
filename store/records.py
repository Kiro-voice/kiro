"""What kiro can do with the shop's records. Each function saves or reads, and returns a structured result (a dict).

Results always have "status": "saved", "not_saved", "ok" (for reads) or "not_found".
Every saved entry gets an id like sale-12, stock-5 or udhaar-3, so a mistake can be fixed later with correct_entry.
Money is in rupees.
"""

from datetime import datetime, time as day_start
from zoneinfo import ZoneInfo

from sqlalchemy import select

from store.database import Session
from store.models import Customer, Item, Sale, StockEntry, UdhaarEntry
from store.names import best_match, close_names
from voice.config import settings

SHOP_TIME = ZoneInfo("Asia/Kolkata")


def num(x: float) -> float | int:
    """3.0 -> 3, 2.5 -> 2.5 (so results read cleanly)."""
    return int(x) if float(x).is_integer() else round(x, 2)


# ---------- finding things by spoken name ----------

def find_item(session, spoken: str) -> Item | None:
    items = session.scalars(select(Item)).all()
    return best_match(spoken, {**{i.name: i for i in items}, **{i.name_en: i for i in items}})


def find_customer(session, spoken: str) -> Customer | None:
    return best_match(spoken, {c.name: c for c in session.scalars(select(Customer)).all()})


def unknown_item(session, spoken: str) -> dict:
    return {
        "status": "not_saved", "reason": "unknown_item", "name": spoken,
        "similar": close_names(spoken, list(session.scalars(select(Item.name)))),
        "next": "Ask the shopkeeper if he meant one of the similar items, or if it's a new item. For a new item, "
                "ask its unit and selling price; after he answers, call add_item, then save again.",
    }


def unknown_customer(session, spoken: str) -> dict:
    return {
        "status": "not_saved", "reason": "unknown_customer", "name": spoken,
        "similar": close_names(spoken, list(session.scalars(select(Customer.name)))),
        "next": "Ask the shopkeeper if he meant one of the similar customers, or if it's a new customer. "
                "After he confirms a new one, call add_customer, then save again.",
    }


def refresh_udhaar(session, customer: Customer) -> float:
    """Recounts a customer's udhaar after a change: the balance after each of their entries, and their balance now."""
    session.flush()
    entries = session.scalars(select(UdhaarEntry).where(UdhaarEntry.customer_id == customer.id)
                              .order_by(UdhaarEntry.created_at, UdhaarEntry.id)).all()
    balance = 0.0
    for entry in entries:
        balance += entry.amount if entry.kind == "given" else -entry.amount
        entry.balance_after = balance
    customer.udhaar_balance = balance
    return balance


def set_sale_udhaar(session, sale: Sale, amount: float) -> None:
    """Changes how much of a sale is on udhaar, keeping its udhaar entry and payment mode in step."""
    entry = session.scalar(select(UdhaarEntry).where(UdhaarEntry.sale_id == sale.id))
    if entry is not None:
        if amount > 0:
            entry.amount = amount
        else:
            session.delete(entry)
    sale.udhaar_amount = amount
    if amount > 0 and amount >= sale.total:
        sale.payment_mode = "udhaar"
    elif sale.payment_mode == "udhaar":
        sale.payment_mode = "cash"


def stock_alerts(item: Item, before: float) -> list[str]:
    if item.stock < 0:
        return [f"stock_count_wrong: the count showed only {num(before)} {item.unit} before this; tell the shopkeeper"]
    if item.stock < item.low_stock_limit:
        return [f"low_stock: only {num(item.stock)} {item.unit} left; mention it for the next order"]
    return []


def needs_double_check(tool: str, item: Item, quantity: float, total: float | None = None) -> dict | None:
    """A sale over big_sale_total rupees, or a sale / stock-in above the item's large-quantity limit, isn't saved
    until the shopkeeper confirms it."""
    why = []
    if total is not None and total > settings["big_sale_total"]:
        why.append(f"total_over_{num(settings['big_sale_total'])}_rupees")
    if quantity > item.large_quantity_limit:
        why.append(f"quantity_over_{num(item.large_quantity_limit)}_{item.unit}")
    if not why:
        return None
    result = {"status": "not_saved", "reason": "needs_double_check", "why": why, "item": item.name,
              "quantity": num(quantity), "unit": item.unit}
    if total is not None:
        result["total"] = num(total)
    result["next"] = (f"Read it back and ask the shopkeeper to confirm. Only after he says yes (in his next message) "
                      f"call {tool} again with the same values; if he gives a different number, use that instead.")
    return result


def item_info(item: Item) -> dict:
    return {"item": item.name, "unit": item.unit, "stock": num(item.stock), "price": num(item.price),
            "low_stock": item.stock < item.low_stock_limit}


# ---------- saving ----------

def stock_in(item: str, quantity: float, double_checked: bool = False) -> dict:
    with Session() as session:
        found = find_item(session, item)
        if found is None:
            return unknown_item(session, item)
        if not double_checked and (check := needs_double_check("stock_in", found, quantity)):
            return check
        found.stock += quantity
        entry = StockEntry(item=found, quantity=quantity)
        session.add(entry)
        session.commit()
        return {"status": "saved", "entry_id": f"stock-{entry.id}", "type": "stock_in", "item": found.name,
                "quantity": num(quantity), "unit": found.unit, "stock_now": num(found.stock)}


PAYMENT_MODES = ("cash", "upi", "udhaar")


def record_sale(item: str, quantity: float, payment_mode: str = "cash", udhaar_amount: float | None = None,
                price_each: float | None = None, customer: str | None = None, double_checked: bool = False) -> dict:
    """payment_mode udhaar with no udhaar_amount puts the whole total on udhaar. With an udhaar_amount, only that part
    is udhaar and the rest counts as paid by payment_mode (cash unless upi). The udhaar goes into the customer's
    account in the same step."""
    if payment_mode not in PAYMENT_MODES:
        return {"status": "not_saved", "reason": f"payment_mode must be one of {', '.join(PAYMENT_MODES)}"}
    if (payment_mode == "udhaar" or udhaar_amount) and not customer:
        return {"status": "not_saved", "reason": "missing_customer",
                "next": "A sale on udhaar needs the customer's name. Ask the shopkeeper whose udhaar it is."}
    with Session() as session:
        found = find_item(session, item)
        if found is None:
            return unknown_item(session, item)
        buyer = None
        if customer:
            buyer = find_customer(session, customer)
            if buyer is None:
                return unknown_customer(session, customer)
        price = price_each or found.price
        total = quantity * price
        udhaar = total if payment_mode == "udhaar" and udhaar_amount is None else (udhaar_amount or 0)
        if udhaar > total:
            return {"status": "not_saved", "reason": "udhaar_more_than_total", "total": num(total),
                    "udhaar_amount": num(udhaar),
                    "next": "The udhaar is more than this sale's total. Ask the shopkeeper if it is part of this sale "
                            "or separate udhaar (add_udhaar)."}
        if not double_checked and (check := needs_double_check("record_sale", found, quantity, total)):
            return check
        before = found.stock
        found.stock -= quantity
        mode = "udhaar" if udhaar > 0 and udhaar >= total else ("cash" if payment_mode == "udhaar" else payment_mode)
        sale = Sale(item=found, quantity=quantity, price_each=price, payment_mode=mode, udhaar_amount=udhaar,
                    customer=buyer, customer_name=buyer.name if buyer else None)
        session.add(sale)
        if udhaar:
            entry = UdhaarEntry(customer=buyer, customer_name=buyer.name, kind="given", amount=udhaar, sale=sale)
            session.add(entry)
            owes = refresh_udhaar(session, buyer)
        session.commit()
        result = {"status": "saved", "entry_id": f"sale-{sale.id}", "type": "sale", "item": found.name,
                  "quantity": num(quantity), "unit": found.unit, "price_each": num(sale.price_each),
                  "total": num(sale.total), "payment_mode": mode, "udhaar_amount": num(udhaar),
                  "paid_now": num(total - udhaar), "customer": buyer.name if buyer else None}
        if udhaar:
            result |= {"udhaar_entry_id": f"udhaar-{entry.id}", "customer_owes_now": num(max(owes, 0))}
        return result | {"stock_now": num(found.stock), "alerts": stock_alerts(found, before)}


def add_udhaar(customer: str, amount: float) -> dict:
    with Session() as session:
        found = find_customer(session, customer)
        if found is None:
            return unknown_customer(session, customer)
        entry = UdhaarEntry(customer=found, customer_name=found.name, kind="given", amount=amount)
        session.add(entry)
        owes = refresh_udhaar(session, found)
        session.commit()
        return {"status": "saved", "entry_id": f"udhaar-{entry.id}", "type": "udhaar_given", "customer": found.name,
                "amount": num(amount), "customer_owes_now": num(max(owes, 0))}


def udhaar_paid(customer: str, amount: float) -> dict:
    with Session() as session:
        found = find_customer(session, customer)
        if found is None:
            return unknown_customer(session, customer)
        entry = UdhaarEntry(customer=found, customer_name=found.name, kind="paid", amount=amount)
        session.add(entry)
        balance = refresh_udhaar(session, found)
        session.commit()
        alerts = [f"paid_extra: they paid {num(-balance)} more than they owed"] if balance < 0 else []
        return {"status": "saved", "entry_id": f"udhaar-{entry.id}", "type": "udhaar_paid", "customer": found.name,
                "amount": num(amount), "customer_owes_now": num(max(balance, 0)), "alerts": alerts}


def add_customer(name: str) -> dict:
    with Session() as session:
        existing = find_customer(session, name)
        if existing:
            return {"status": "not_saved", "reason": "already_exists", "existing_name": existing.name,
                    "next": f"Use the existing customer {existing.name}."}
        session.add(Customer(name=name))
        session.commit()
        return {"status": "saved", "type": "new_customer", "customer": name}


def add_item(name: str, name_en: str, unit: str, price: float) -> dict:
    with Session() as session:
        existing = find_item(session, name) or find_item(session, name_en)
        if existing:
            return {"status": "not_saved", "reason": "already_exists", "existing_name": existing.name,
                    "next": f"Use the existing item {existing.name}."}
        item = Item(name=name, name_en=name_en, unit=unit, price=price, stock=0, low_stock_limit=settings["low_stock_limit"],
                    large_quantity_limit=settings["large_quantity_limit"])
        session.add(item)
        session.commit()
        return {"status": "saved", "type": "new_item", **item_info(item)}


def update_price(item: str, new_price: float) -> dict:
    with Session() as session:
        found = find_item(session, item)
        if found is None:
            return unknown_item(session, item)
        old_price = found.price
        found.price = new_price
        session.commit()
        return {"status": "saved", "type": "price_change", "item": found.name, "unit": found.unit,
                "old_price": num(old_price), "new_price": num(new_price)}


ENTRY_KINDS = {"sale": Sale, "stock": StockEntry, "udhaar": UdhaarEntry}


def correct_entry(entry_id: str, new_value: float) -> dict:
    """new_value is the right quantity (sale, stock) or amount (udhaar); 0 removes the entry.
    A sale and the udhaar it created stay in step: fixing or removing one fixes the other."""
    kind, _, number = entry_id.partition("-")
    if kind not in ENTRY_KINDS or not number.isdigit():
        return {"status": "not_found", "reason": f"{entry_id} isn't an entry id (they look like sale-12, stock-5, udhaar-3)"}
    with Session() as session:
        entry = session.get(ENTRY_KINDS[kind], int(number))
        if entry is None:
            return {"status": "not_found", "reason": f"there is no entry {entry_id}"}
        result = {"status": "saved", "type": "correction", "entry_id": entry_id, "removed": new_value == 0}
        customer = None
        if kind == "udhaar":
            customer, sale = entry.customer, entry.sale
            if sale is not None and new_value > sale.total:
                return {"status": "not_saved", "reason": "udhaar_more_than_sale_total", "sale": f"sale-{sale.id}",
                        "sale_total": num(sale.total), "next": "Ask the shopkeeper what he meant."}
            result |= {"customer": customer.name, "udhaar_kind": entry.kind, "old_amount": num(entry.amount),
                       "new_amount": num(new_value)}
            if sale is not None:
                set_sale_udhaar(session, sale, new_value)
                result["sale"] = f"sale-{sale.id}"
            elif new_value == 0:
                session.delete(entry)
            else:
                entry.amount = new_value
        else:
            item = entry.item
            before = item.stock
            item.stock += (new_value - entry.quantity) if kind == "stock" else (entry.quantity - new_value)
            result |= {"entry_type": "stock_in" if kind == "stock" else "sale", "item": item.name, "unit": item.unit,
                       "old_quantity": num(entry.quantity), "new_quantity": num(new_value)}
            old_total = entry.total if kind == "sale" else 0
            entry.quantity = new_value
            if kind == "sale" and entry.udhaar_amount:
                customer = entry.customer
                whole = entry.udhaar_amount >= old_total  # all on udhaar: the udhaar follows the new total
                udhaar = entry.total if whole else min(entry.udhaar_amount, entry.total)
                set_sale_udhaar(session, entry, udhaar)
                result |= {"customer": customer.name, "udhaar_amount_now": num(udhaar)}
            if new_value == 0:
                session.delete(entry)
        if customer is not None:
            result["customer_owes_now"] = num(max(refresh_udhaar(session, customer), 0))
        session.commit()
        if kind != "udhaar":
            result |= {"stock_now": num(item.stock), "alerts": stock_alerts(item, before)}
        return result


# ---------- reading ----------

def check_stock(item: str | None = None) -> dict:
    with Session() as session:
        if item:
            found = find_item(session, item)
            if found is None:
                return {**unknown_item(session, item), "status": "not_found"}
            return {"status": "ok", **item_info(found)}
        items = session.scalars(select(Item).order_by(Item.name_en)).all()
        return {"status": "ok", "items": [item_info(i) for i in items],
                "low_stock": [i.name for i in items if i.stock < i.low_stock_limit]}


def restock_list() -> dict:
    """Items below their low-stock limit, and how many to order to bring each one back up to the limit."""
    with Session() as session:
        low = session.scalars(select(Item).where(Item.stock < Item.low_stock_limit).order_by(Item.name_en)).all()
        return {"status": "ok", "items": [{"item": i.name, "unit": i.unit, "stock": num(i.stock),
                                           "low_stock_limit": num(i.low_stock_limit),
                                           "order": num(i.low_stock_limit - i.stock)} for i in low]}


def udhaar_list(customer: str | None = None) -> dict:
    with Session() as session:
        if customer:
            found = find_customer(session, customer)
            if found is None:
                return {**unknown_customer(session, customer), "status": "not_found"}
            return {"status": "ok", "customer": found.name, "owes": num(max(found.udhaar_balance, 0))}
        owing = [(c.name, c.udhaar_balance) for c in session.scalars(select(Customer)).all()]
        owing = sorted([(name, b) for name, b in owing if b > 0], key=lambda x: -x[1])
        return {"status": "ok", "pending": [{"customer": name, "owes": num(b)} for name, b in owing],
                "total": num(sum(b for _, b in owing))}


def today_start_utc() -> datetime:
    midnight = datetime.combine(datetime.now(SHOP_TIME).date(), day_start(), SHOP_TIME)
    return midnight.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)


def today_sales() -> dict:
    """Every sale today, one by one: time, item, quantity, total, how it was paid, udhaar, and who bought it."""
    with Session() as session:
        sales = session.scalars(select(Sale).where(Sale.created_at >= today_start_utc()).order_by(Sale.id)).all()
        utc = ZoneInfo("UTC")
        return {"status": "ok", "sales": [
            {"entry_id": f"sale-{s.id}", "time": s.created_at.replace(tzinfo=utc).astimezone(SHOP_TIME).strftime("%H:%M"),
             "item": s.item.name, "quantity": num(s.quantity), "unit": s.item.unit, "total": num(s.total),
             "payment_mode": s.payment_mode, "udhaar_amount": num(s.udhaar_amount), "customer": s.customer_name}
            for s in sales]}


def today_summary() -> dict:
    with Session() as session:
        since = today_start_utc()
        sales = session.scalars(select(Sale).where(Sale.created_at >= since)).all()
        stock_ins = session.scalars(select(StockEntry).where(StockEntry.created_at >= since)).all()
        udhaar = session.scalars(select(UdhaarEntry).where(UdhaarEntry.created_at >= since)).all()
        low = session.scalars(select(Item).where(Item.stock < Item.low_stock_limit)).all()

        sold: dict[tuple, list] = {}
        for s in sales:
            key = (s.item.name, s.item.unit)
            sold.setdefault(key, [0, 0])
            sold[key][0] += s.quantity
            sold[key][1] += s.total
        return {
            "status": "ok",
            "sales_count": len(sales),
            "sales_total": num(sum(s.total for s in sales)),
            "sales_by_payment_mode": {"cash": num(sum(s.total - s.udhaar_amount for s in sales if s.payment_mode == "cash")),
                                      "upi": num(sum(s.total - s.udhaar_amount for s in sales if s.payment_mode == "upi")),
                                      "udhaar": num(sum(s.udhaar_amount for s in sales))},
            "sold": [{"item": name, "unit": unit, "quantity": num(q), "total": num(t)} for (name, unit), (q, t) in sold.items()],
            "stock_in": [{"item": e.item.name, "unit": e.item.unit, "quantity": num(e.quantity)} for e in stock_ins],
            "udhaar_given": num(sum(e.amount for e in udhaar if e.kind == "given")),
            "udhaar_paid_back": num(sum(e.amount for e in udhaar if e.kind == "paid")),
            "low_stock": [{"item": i.name, "unit": i.unit, "stock": num(i.stock)} for i in low],
        }


# ---------- names, for the agent's prompt and speech-to-text keyterms ----------

def shop_names() -> tuple[list[Item], list[str]]:
    with Session() as session:
        items = session.scalars(select(Item).order_by(Item.id)).all()
        customers = list(session.scalars(select(Customer.name).order_by(Customer.id)))
        return items, customers


# ---------- dashboard (for the page, not the agent) ----------

def shop_time(created_at: datetime, with_date: bool = False) -> str:
    local = created_at.replace(tzinfo=ZoneInfo("UTC")).astimezone(SHOP_TIME)
    return local.strftime("%d %b, %H:%M" if with_date else "%H:%M")


def dashboard() -> dict:
    """Everything the dashboard shows: today's totals, stock, today's sales, who owes udhaar, recent udhaar entries."""
    with Session() as session:
        since = today_start_utc()
        items = session.scalars(select(Item).order_by(Item.name_en)).all()
        sales = session.scalars(select(Sale).where(Sale.created_at >= since).order_by(Sale.id.desc())).all()
        owing = session.scalars(select(Customer).where(Customer.udhaar_balance > 0)
                                .order_by(Customer.udhaar_balance.desc())).all()
        ledger = session.scalars(select(UdhaarEntry).order_by(UdhaarEntry.created_at.desc(), UdhaarEntry.id.desc())
                                .limit(40)).all()
        low = [i for i in items if i.stock < i.low_stock_limit]
        paid = lambda mode: num(sum(s.total - s.udhaar_amount for s in sales if s.payment_mode == mode))
        return {
            "today": {"sales_total": num(sum(s.total for s in sales)), "sales_count": len(sales),
                      "cash": paid("cash"), "upi": paid("upi"), "udhaar": num(sum(s.udhaar_amount for s in sales))},
            "udhaar_pending": num(sum(c.udhaar_balance for c in owing)),
            "customers_owing": len(owing),
            "low_stock": [i.name for i in low],
            "items": [{"name": i.name, "name_en": i.name_en, "unit": i.unit, "price": num(i.price),
                       "stock": num(i.stock), "low_stock_limit": num(i.low_stock_limit),
                       "low": i.stock < i.low_stock_limit} for i in items],
            "sales": [{"id": f"sale-{s.id}", "time": shop_time(s.created_at), "item": s.item.name,
                       "item_en": s.item.name_en, "quantity": num(s.quantity), "unit": s.item.unit,
                       "total": num(s.total), "payment_mode": s.payment_mode, "udhaar_amount": num(s.udhaar_amount),
                       "customer": s.customer_name} for s in sales],
            "accounts": [{"name": c.name, "owes": num(c.udhaar_balance)} for c in owing],
            "ledger": [{"id": f"udhaar-{e.id}", "time": shop_time(e.created_at, with_date=True),
                        "customer": e.customer_name, "kind": e.kind, "amount": num(e.amount),
                        "balance_after": num(e.balance_after), "sale": f"sale-{e.sale_id}" if e.sale_id else None}
                       for e in ledger],
        }
