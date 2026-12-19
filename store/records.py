"""What kiro can do with the shop's records. Each function saves or reads, and returns a structured result (a dict).

Results always have "status": "saved", "not_saved", "ok" (for reads), "not_in_list" (an item lookup) or "not_found".
Every saved entry gets an id like sale-12, stock-5 or udhaar-3, so a mistake can be fixed later with correct_entry.
Money is in rupees.
"""

from datetime import datetime, time as day_start
from decimal import Decimal
from math import isfinite
from zoneinfo import ZoneInfo

from sqlalchemy import func, select

from store.database import Session
from store.models import Customer, Expense, Item, LedgerDraft, Sale, StockCount, StockEntry, UdhaarEntry
from store.names import best_match, close_names
from store.customers import resolve_customer
from voice.config import settings

SHOP_TIME = ZoneInfo("Asia/Kolkata")


def num(x: float) -> float | int:
    """3.0 -> 3, 2.5 -> 2.5 (so results read cleanly). Three decimals keep grams of a kilo (0.833); money has two at most."""
    return int(x) if float(x).is_integer() else round(x, 3)


# ---------- finding things by spoken name ----------

def find_item(session, spoken: str) -> Item | None:
    items = session.scalars(select(Item)).all()
    return best_match(spoken, {**{i.name: i for i in items}, **{i.name_en: i for i in items}})


def find_customer(session, spoken: str) -> Customer | None:
    return best_match(spoken, {c.name: c for c in session.scalars(select(Customer)).all()})


def unknown_item(session, spoken: str) -> dict:
    similar = close_names(spoken, list(session.scalars(select(Item.name))))
    guess = f"क्या आपका मतलब {' या '.join(similar[:2])} है? " if similar else ""
    return {
        "status": "not_saved", "reason": "unknown_item", "name": spoken, "similar": similar,
        "question": f"{spoken} सामान की सूची में नहीं है। {guess}नया सामान है तो एक का दाम और इकाई बताइए, पीस, पैकेट या किलो।",
        "next": "The shop code asks the owner whether this is a new item. Don't ask again; carry on with the request's other writes.",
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
    balance = Decimal("0")
    for entry in entries:
        amount = Decimal(str(entry.amount))
        balance += amount if entry.kind == "given" else -amount
        entry.balance_after = float(balance)
    customer.udhaar_balance = float(balance)
    return float(balance)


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
    if not isfinite(quantity) or quantity <= 0:
        return {"status": "not_saved", "reason": "Quantity must be positive and finite"}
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
    if not isfinite(quantity) or quantity <= 0 or (price_each is not None and (not isfinite(price_each) or price_each <= 0)):
        return {"status": "not_saved", "reason": "Quantity and unit price must be positive and finite"}
    if udhaar_amount is not None and (not isfinite(udhaar_amount) or udhaar_amount < 0):
        return {"status": "not_saved", "reason": "Udhaar amount must be nonnegative and finite"}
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
        price = found.price if price_each is None else price_each
        total = quantity * price
        if not isfinite(price) or price <= 0 or not isfinite(total):
            return {"status": "not_saved", "reason": "Selling price and total must be positive and finite"}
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
    if not isfinite(amount) or amount <= 0:
        return {"status": "not_saved", "reason": "Amount must be positive and finite"}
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
    if not isfinite(amount) or amount <= 0:
        return {"status": "not_saved", "reason": "Amount must be positive and finite"}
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
    if not name.strip():
        return {"status": "not_saved", "reason": "Customer name is required"}
    with Session() as session:
        existing = find_customer(session, name)
        if existing:
            return {"status": "not_saved", "reason": "already_exists", "existing_name": existing.name,
                    "next": f"Use the existing customer {existing.name}."}
        session.add(Customer(name=name))
        session.commit()
        return {"status": "saved", "type": "new_customer", "customer": name}


def add_item(name: str, name_en: str, unit: str, price: float) -> dict:
    if not all(value.strip() for value in (name, name_en, unit)) or not isfinite(price) or price <= 0:
        return {"status": "not_saved", "reason": "Provide item names, unit and a positive finite price"}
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
    if not isfinite(new_price) or new_price <= 0:
        return {"status": "not_saved", "reason": "Price must be positive and finite"}
    with Session() as session:
        found = find_item(session, item)
        if found is None:
            return unknown_item(session, item)
        old_price = found.price
        found.price = new_price
        session.commit()
        return {"status": "saved", "type": "price_change", "item": found.name, "unit": found.unit,
                "old_price": num(old_price), "new_price": num(new_price)}


ENTRY_KINDS = {"sale": Sale, "stock": StockEntry, "udhaar": UdhaarEntry, "expense": Expense}


def correct_payment_mode(entry_id: str, payment_mode: str) -> dict:
    with Session() as session:
        result = apply_payment_correction(session, entry_id, payment_mode)
        if result["status"] == "saved":
            session.commit()
        return result


def apply_payment_correction(session, entry_id: str, payment_mode: str) -> dict:
    kind, _, number = entry_id.partition("-")
    if kind != "sale" or not number.isdigit() or payment_mode not in ("cash", "upi"):
        return {"status": "not_saved", "reason": "Provide a sale ID and cash or upi"}
    sale = session.get(Sale, int(number))
    if sale is None or sale.payment_mode not in ("cash", "upi"):
        return {"status": "not_saved", "reason": "Only existing cash/UPI sales can switch payment mode; credit conversion needs clarification"}
    old_mode = sale.payment_mode
    sale.payment_mode = payment_mode
    if sale.cash_paise is not None:
        paid = round((sale.total - sale.udhaar_amount) * 100)
        sale.cash_paise = paid if payment_mode == "cash" else 0
        sale.upi_paise = paid if payment_mode == "upi" else 0
    session.flush()
    return {"status": "saved", "type": "payment_correction", "entry_id": entry_id,
            "old_payment_mode": old_mode, "payment_mode": payment_mode,
            "paid_amount": num(sale.total - sale.udhaar_amount)}


def correct_entry(entry_id: str, new_value: float) -> dict:
    with Session() as session:
        result = apply_correction(session, entry_id, new_value)
        if result["status"] == "saved":
            session.commit()
        return result


def apply_correction(session, entry_id: str, new_value: float) -> dict:
    """new_value is the right quantity (sale, stock) or amount (udhaar); 0 removes the entry.
    A sale and the udhaar it created stay in step: fixing or removing one fixes the other."""
    if not isfinite(new_value) or new_value < 0:
        return {"status": "not_saved", "reason": "Correction must be nonnegative and finite"}
    kind, _, number = entry_id.partition("-")
    if kind not in ENTRY_KINDS or not number.isdigit():
        return {"status": "not_found", "reason": f"{entry_id} isn't an entry id (they look like sale-12, stock-5, udhaar-3)"}
    entry = session.get(ENTRY_KINDS[kind], int(number))
    if entry is None:
        return {"status": "not_found", "reason": f"there is no entry {entry_id}"}
    result = {"status": "saved", "type": "correction", "entry_id": entry_id, "removed": new_value == 0}
    if kind == "expense":
        paise = Decimal(str(new_value)) * 100
        if paise != paise.to_integral_value():
            return {"status": "not_saved", "reason": "Expense must have at most two decimal places"}
        result |= {"entry_type": "expense", "description": entry.description,
                   "old_amount": num(entry.amount_paise / 100), "new_amount": num(new_value)}
        if new_value == 0:
            session.delete(entry)
        else:
            entry.amount_paise = int(paise)
        session.flush()
        return result
    if kind == "sale" and entry.cash_paise is not None and (entry.discount_paise or entry.payment_mode == "split"):
        return {"status": "not_saved", "reason": "Split/discount bill corrections need the complete revised bill"}
    if kind == "udhaar" and entry.sale is not None and entry.sale.cash_paise is not None:
        return {"status": "not_saved", "reason": "Linked bill credit needs the complete revised bill"}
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
        if kind == "sale":
            entry.gross_paise = None  # a corrected quantity is repriced at the recorded unit price
        if kind == "sale" and entry.udhaar_amount:
            customer = entry.customer
            whole = entry.udhaar_amount >= old_total  # all on udhaar: the udhaar follows the new total
            udhaar = entry.total if whole else min(entry.udhaar_amount, entry.total)
            set_sale_udhaar(session, entry, udhaar)
            result |= {"customer": customer.name, "udhaar_amount_now": num(udhaar)}
        if new_value == 0:
            session.delete(entry)
    if kind == "sale" and entry.cash_paise is not None:
        paid = round((entry.total - entry.udhaar_amount) * 100)
        entry.cash_paise = paid if entry.payment_mode == "cash" else 0
        entry.upi_paise = paid if entry.payment_mode == "upi" else 0
    if customer is not None:
        result["customer_owes_now"] = num(max(refresh_udhaar(session, customer), 0))
    session.flush()
    if kind != "udhaar":
        result |= {"stock_now": num(item.stock), "alerts": stock_alerts(item, before)}
    return result


# ---------- reading ----------


def check_stock(item: str | None = None) -> dict:
    with Session() as session:
        if item:
            found = find_item(session, item)
            if found is None:
                similar = unknown_item(session, item)["similar"]
                return {"status": "not_in_list", "item": item, "similar": similar,
                        "next": "This item is not in the shop's list (Known items)."}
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
            found, error = resolve_customer(session, customer)
            if error:
                return error | ({"question": f"{customer} नाम का कोई ग्राहक नहीं मिला।"} if error["reason"] == "unknown_customer" else {})
            return {"status": "ok", "customer": found.name, "owes": num(max(found.udhaar_balance, 0))}
        owing = [(c.name, c.udhaar_balance) for c in session.scalars(select(Customer)).all()]
        owing = sorted([(name, b) for name, b in owing if b > 0], key=lambda x: -x[1])
        return {"status": "ok", "pending": [{"customer": name, "owes": num(b)} for name, b in owing],
                "total": num(sum(b for _, b in owing))}


def today_start_utc() -> datetime:
    midnight = datetime.combine(datetime.now(SHOP_TIME).date(), day_start(), SHOP_TIME)
    return midnight.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)


MONTHS = ("जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर")


def spoken_time(created_at: datetime, with_date: bool = False) -> str:
    """A saved time the way people say it, for the model to repeat: "दोपहर 2 बजकर 10 मिनट", not "14:10", which the
    voice read out as fourteen ten. With the date: "आज", "कल" or "10 दिसंबर" first."""
    local = created_at.replace(tzinfo=ZoneInfo("UTC")).astimezone(SHOP_TIME)
    part = "रात" if local.hour < 4 or local.hour >= 20 else "सुबह" if local.hour < 12 else "दोपहर" if local.hour < 16 else "शाम"
    hour = local.hour % 12 or 12
    text = f"{part} {hour} बजे" if local.minute == 0 else f"{part} {hour} बजकर {local.minute} मिनट"
    if not with_date:
        return text
    days = (datetime.now(SHOP_TIME).date() - local.date()).days
    day = "आज" if days == 0 else "कल" if days == 1 else f"{local.day} {MONTHS[local.month - 1]}"
    return f"{day} {text}"


def today_sales() -> dict:
    """Every sale today, one by one: time, item, quantity, total, how it was paid, udhaar, and who bought it."""
    with Session() as session:
        sales = session.scalars(select(Sale).where(Sale.created_at >= today_start_utc()).order_by(Sale.id)).all()
        return {"status": "ok", "sales": [
            {"entry_id": f"sale-{s.id}", "time": spoken_time(s.created_at),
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
            "sales_by_payment_mode": {"cash": num(sum(s.paid_by("cash") for s in sales)),
                                      "upi": num(sum(s.paid_by("upi") for s in sales)),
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


def draft_row(draft: LedgerDraft) -> dict:
    """One proposal or saved transaction, as kiro read it back."""
    return {"id": draft.id[:8], "kind": draft.kind, "status": draft.status, "readback": draft.readback,
            "auto": draft.auto_committed, "time": shop_time(draft.created_at, with_date=True),
            "expires": shop_time(draft.expires_at), "expired": draft.expires_at < datetime.utcnow(),
            "committed": shop_time(draft.committed_at) if draft.committed_at else None}


def dashboard() -> dict:
    """Everything the dashboard shows: today's totals, stock, today's sales, who owes udhaar, recent udhaar entries,
    expenses, deliveries and stock counts, proposals waiting for the owner's yes, and the journal of saved transactions."""
    with Session() as session:
        since = today_start_utc()
        expenses = session.scalars(select(Expense).order_by(Expense.id.desc()).limit(30)).all()
        expenses_today = session.scalar(select(func.coalesce(func.sum(Expense.amount_paise), 0))
                                        .where(Expense.created_at >= since))
        deliveries = session.scalars(select(StockEntry).order_by(StockEntry.id.desc()).limit(30)).all()
        counts = session.scalars(select(StockCount).order_by(StockCount.id.desc()).limit(30)).all()
        waiting = session.scalars(select(LedgerDraft).where(LedgerDraft.status.in_(("pending", "parked")))
                                  .order_by(LedgerDraft.created_at.desc())).all()
        journal = session.scalars(select(LedgerDraft).where(LedgerDraft.status.not_in(("pending", "parked")))
                                  .order_by(LedgerDraft.created_at.desc()).limit(40)).all()
        items = session.scalars(select(Item).order_by(Item.name_en)).all()
        sales = session.scalars(select(Sale).where(Sale.created_at >= since).order_by(Sale.id.desc())).all()
        owing = session.scalars(select(Customer).where(Customer.udhaar_balance > 0)
                                .order_by(Customer.udhaar_balance.desc())).all()
        ledger = session.scalars(select(UdhaarEntry).order_by(UdhaarEntry.created_at.desc(), UdhaarEntry.id.desc())
                                .limit(40)).all()
        low = [i for i in items if i.stock < i.low_stock_limit]
        paid = lambda mode: num(sum(s.paid_by(mode) for s in sales))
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
            "expenses_today": num(expenses_today / 100),
            "expenses": [{"id": f"expense-{e.id}", "time": shop_time(e.created_at, with_date=True),
                          "description": e.description, "amount": num(e.amount_paise / 100),
                          "payment_mode": e.payment_mode} for e in expenses],
            "deliveries": [{"id": f"stock-{d.id}", "time": shop_time(d.created_at, with_date=True), "item": d.item.name,
                            "item_en": d.item.name_en, "quantity": num(d.quantity), "unit": d.item.unit,
                            "at": d.created_at.isoformat()} for d in deliveries],
            # the owner's counts when a sale was bigger than the stock on record
            "stock_counts": [{"id": f"count-{c.id}", "time": shop_time(c.created_at, with_date=True), "item": c.item.name,
                              "item_en": c.item.name_en, "recorded": num(c.recorded), "counted": num(c.counted),
                              "unit": c.item.unit, "at": c.created_at.isoformat()} for c in counts],
            "waiting": [draft_row(d) for d in waiting],
            "journal": [draft_row(d) for d in journal],
        }
