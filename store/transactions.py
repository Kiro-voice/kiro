"""Validated, atomic ledger operations. The model never authorizes a commit.

Money is checked in integer paise. Pending proposals live outside the ledger;
confirmations use the stored payload, not fresh model arguments.
"""

import hashlib
import json
import re
import time
from contextlib import contextmanager
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from uuid import uuid4

from sqlalchemy import select

from store import records
from store.models import Customer, Expense, Item, LedgerDraft, Sale, StockCount, StockEntry, UdhaarEntry, now
from store.customers import resolve_customer
from store.names import best_match
from voice.config import settings

CONFIRM_TOTAL = settings["big_sale_total"]
CONFIRM_QUANTITY = settings["large_quantity_limit"]
CONFIRM_LINES = 5
PENDING_SECONDS = 600
UNDO_SECONDS = 120



def dump(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def paise(value, *, positive=False):
    try:
        number = Decimal(str(value)) * 100
        if not number.is_finite() or number < 0 or (positive and number == 0) or number != number.to_integral_value():
            raise ValueError
        if number > 100_000_000_00:
            raise ValueError
        return int(number)
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError("रकम सही बताइए: रुपये में अधिकतम दो दशमलव और कोई ऋणात्मक रकम नहीं।") from None


def quantity(value):
    try:
        number = Decimal(str(value))
        if not number.is_finite() or number <= 0 or number > 1_000_000 or number != number.quantize(Decimal("0.001")):
            raise ValueError
        return float(number)
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError("मात्रा सही और शून्य से ज़्यादा बताइए।") from None


# Units an owner may say for a loose item, as (the shop's unit they belong to, how many of it one is)
UNITS = {**dict.fromkeys(("ग्राम", "gram", "grams", "gm", "gms", "g"), ("किलो", Decimal("0.001"))),
         **dict.fromkeys(("किलो", "किलोग्राम", "kilo", "kilos", "kg", "kgs"), ("किलो", Decimal(1))),
         **dict.fromkeys(("ml", "मिली", "मिलीलीटर", "एमएल", "millilitre", "milliliter"), ("लीटर", Decimal("0.001"))),
         **dict.fromkeys(("लीटर", "litre", "liter", "litres", "liters", "ltr", "l"), ("लीटर", Decimal(1)))}
COUNTED = {"पैकेट", "packet", "packets", "pkt", "पीस", "piece", "pieces", "pcs", "बोतल", "bottle", "bottles"}
LOOSE = {"किलो", "लीटर"}


def in_item_unit(said, item_unit):
    """How many of the item's own unit one said unit is: 250 ग्राम of a किलो item is 0.25. None when the two
    don't go together (ग्राम of something sold by the packet)."""
    key = (said or "").strip().casefold()
    if not key or key == item_unit.casefold():
        return Decimal(1)
    if key in UNITS:
        base, factor = UNITS[key]
        return factor if base == item_unit else None
    return None if key in COUNTED and item_unit in LOOSE else Decimal(1)


def amount_of(quantity, unit):
    """A quantity as said aloud: under a किलो or लीटर in grams or millilitres."""
    if unit in LOOSE and quantity < 1:
        return f"{quantity * 1000:g} {'ग्राम' if unit == 'किलो' else 'मिलीलीटर'}"
    return f"{quantity:g} {unit}"


def rejected(reason, question, **fields):
    return {"status": "not_saved", "reason": reason, "question": question, **fields}


@contextmanager
def writing():
    with records.Session() as session:
        # Serialize validation and mutation together, including concurrent websocket turns.
        if session.get_bind().dialect.name == "sqlite":
            session.connection().exec_driver_sql("BEGIN IMMEDIATE")
        try:
            yield session
            session.commit()
        except BaseException:
            session.rollback()
            raise


def entry_snapshot(session, entry_id):
    kind, _, number = entry_id.partition("-")
    model = records.ENTRY_KINDS.get(kind)
    entry = session.get(model, int(number)) if model and number.isdigit() else None
    if entry is None:
        raise ValueError("जिस एंट्री को बदलना है वह नहीं मिली।")
    return {column.name: getattr(entry, column.name) for column in model.__table__.columns if column.name != "created_at"}


def prepare(session, kind, args):
    """Return canonical payload, current-state snapshot, risks, or an actionable rejection."""
    payload, snapshot, risks = dict(args), {}, list(args.get("confirmation_reasons", []))
    if kind in ("bill", "delivery"):
        source_lines = args.get("items", [])
        if not source_lines or len(source_lines) > 100:
            raise ValueError("कम से कम एक और अधिकतम 100 सामान की सूची दीजिए।")
        lines, seen, short = [], set(), []
        for line in source_lines:
            item = records.find_item(session, line["item"])
            if item is None:
                return None, None, None, records.unknown_item(session, line["item"])
            if item.id in seen:
                raise ValueError("एक सामान की मात्रा जोड़कर एक ही पंक्ति में बताइए।")
            seen.add(item.id)
            price = paise(line.get("price_each") if line.get("price_each") is not None else item.price, positive=True)
            if kind == "bill" and line.get("rupees") is not None:
                # "₹30 के चावल": the line costs exactly what was said; the quantity follows from the price
                gross = paise(line["rupees"], positive=True)
                worth = Decimal(gross) / price
                if item.unit not in LOOSE and worth != worth.to_integral_value():
                    return None, None, None, rejected("uneven_amount", f"{gross / 100:g} रुपये में {worth.quantize(Decimal('0.001')).normalize():f} {item.unit} "
                                                      f"{item.name} बनते हैं। कितने {item.unit} बिके?")
                qty = quantity(worth.quantize(Decimal("0.001")))
            else:
                factor = in_item_unit(line.get("unit"), item.unit)
                if factor is None:
                    return None, None, None, rejected("unit_mismatch", f"{item.name} {item.unit} के हिसाब से है। "
                                                      f"कितने {item.unit}, या कितने रुपये का, बताइए।")
                qty = quantity(Decimal(str(line["quantity"])) * factor)
                # 0.125 किलो at 45 rupees is 5.625: rounded to the paisa
                gross = paise((Decimal(str(qty)) * Decimal(price) / 100).quantize(Decimal("0.01"), ROUND_HALF_UP), positive=True) if kind == "bill" else 0
            lines.append({"item_id": item.id, "item": item.name, "unit": item.unit,
                          "quantity": qty, "price_paise": price, "gross_paise": gross})
            # More sold than the books hold: ask how many there really were, never let stock go below zero.
            counted = line.get("stock_before")
            if kind == "bill" and counted is not None:
                counted = quantity(counted) if counted else 0
                lines[-1] |= {"recorded": item.stock, "counted": counted}
                risks.append("स्टॉक की गिनती")
            if kind == "bill" and qty > (item.stock if counted is None else counted):
                short.append((item, qty, counted))
            snapshot[f"item:{item.id}"] = {"price": item.price, "stock": item.stock, "name": item.name, "unit": item.unit}
            if qty > CONFIRM_QUANTITY:
                risks.append(f"{item.name}: मात्रा {qty:g} > {CONFIRM_QUANTITY}")
            if kind == "bill" and price != paise(item.price, positive=True):
                risks.append(f"{item.name}: कैटलॉग से अलग कीमत ₹{price / 100:g}")
            if price > CONFIRM_TOTAL * 100 or price > 2 * paise(item.price, positive=True):
                risks.append(f"{item.name}: असामान्य कीमत ₹{price / 100:g}")
        if short:
            return None, None, None, stock_short(short)
        payload = {"items": lines}
        if len(lines) > CONFIRM_LINES:
            risks.append(f"लंबी सूची: {len(lines)} सामान")
        if kind == "delivery":
            return payload, snapshot, risks, None
        gross = sum(line["gross_paise"] for line in lines)
        discount = paise(args.get("discount", 0))
        total = gross - discount
        if total <= 0:
            raise ValueError("छूट के बाद बिल की रकम शून्य से ज़्यादा होनी चाहिए।")
        if args.get("bill_total") is not None and paise(args["bill_total"]) != total:
            return None, None, None, rejected("bill_total_mismatch", f"सामान और छूट से {total / 100:g} रुपये बनते हैं। सही बिल या कीमत बताइए।", calculated_total=total / 100)
        modes = ("cash", "upi", "udhaar")
        allocations = {mode: 0 if args.get(mode) == "rest" else paise(args.get(mode) or 0) for mode in modes}
        # Only an entirely unspecified allocation uses the shop's cash-sale default.
        if all(args.get(mode) is None for mode in allocations):
            allocations["cash"] = total
        # "rest": the owner named the method but no amount, e.g. the whole bill on udhaar.
        rest = [mode for mode in modes if args.get(mode) == "rest"]
        if rest:
            allocations[rest[0]] = total - sum(allocations.values())
            if allocations[rest[0]] <= 0:
                raise ValueError("बाकी रकम नहीं बचती। हर भुगतान की सही रकम बताइए।")
        missing = total - sum(allocations.values())
        if missing:
            question = (f"बाकी {missing / 100:g} रुपये नकद मिले, उधार हैं, या छूट है?" if missing > 0 else
                        f"भुगतान बिल से {-missing / 100:g} रुपये ज़्यादा है। बिल में लगी रकम बताइए, लौटाया छुट्टा अलग है।")
            return None, None, None, rejected("payment_mismatch", question, missing_amount=missing / 100)
        buyer, added = None, None
        if args.get("customer"):
            buyer, error = resolve_customer(session, args["customer"])
            if error and error["reason"] != "unknown_customer":
                return None, None, None, error
            if buyer:
                snapshot[f"customer:{buyer.id}"] = {"name": buyer.name, "balance": buyer.udhaar_balance}
            elif allocations["udhaar"]:  # a cash buyer's name isn't needed; an udhaar buyer is added on the yes
                added = args["customer"].strip()
                risks.append("नया ग्राहक")
        if allocations["udhaar"] and buyer is None and added is None:
            sold = " और ".join(f"{line['quantity']:g} {line['item']}" for line in lines)
            return None, None, None, rejected("missing_customer", f"{sold} का उधार किसके नाम लिखूँ?")
        if sum(value > 0 for value in allocations.values()) > 1:
            risks.append("मिला-जुला भुगतान")
        if discount:
            risks.append("छूट")
        if total > CONFIRM_TOTAL * 100:
            risks.append(f"बिल ₹{total / 100:g} > ₹{CONFIRM_TOTAL}")
        payload |= {"discount_paise": discount, "total_paise": total, "payments": allocations,
                    "customer_id": buyer.id if buyer else None, "customer": buyer.name if buyer else added,
                    "new_customer": added}
    elif kind in ("credit", "repayment"):
        amount = paise(args["amount"], positive=True)
        buyer, error = resolve_customer(session, args["customer"])
        if error and (kind == "repayment" or error["reason"] != "unknown_customer"):
            return None, None, None, error
        if buyer is None:  # new udhaar for someone not in the list: added on the owner's yes
            payload = {"customer_id": None, "customer": args["customer"].strip(), "amount_paise": amount,
                       "new_customer": args["customer"].strip()}
            risks.append("नया ग्राहक")
            return payload, snapshot, risks, None
        if kind == "repayment" and amount > paise(max(buyer.udhaar_balance, 0)):
            return None, None, None, rejected("overpayment", f"{buyer.name} का बकाया {buyer.udhaar_balance:g} रुपये ही है, पर भुगतान {amount / 100:g} रुपये का बताया। सही रकम बताइए, बकाया से ज़्यादा रकम अभी सेव नहीं कर सकती।")
        payload = {"customer_id": buyer.id, "customer": buyer.name, "amount_paise": amount}
        snapshot[f"customer:{buyer.id}"] = {"name": buyer.name, "balance": buyer.udhaar_balance}
        if amount > CONFIRM_TOTAL * 100:
            risks.append(f"रकम {amount / 100:g} > {CONFIRM_TOTAL}")
    elif kind == "expense":
        amount = paise(args["amount"], positive=True)
        if args.get("payment_mode", "cash") not in ("cash", "upi") or not args["description"].strip() or len(args["description"]) > 200:
            raise ValueError("खर्च का नाम और नकद या UPI बताइए।")
        payload = {"description": args["description"].strip(), "amount_paise": amount, "payment_mode": args.get("payment_mode", "cash")}
        if amount > CONFIRM_TOTAL * 100:
            risks.append("बड़ा खर्च")
    elif kind in ("correction", "payment_correction"):
        state = snapshot["entry"] = entry_snapshot(session, args["entry_id"])
        entry_kind = args["entry_id"].split("-")[0]
        if kind == "correction":
            if entry_kind in ("udhaar", "expense"):
                value = paise(args["new_value"])
            else:
                value = quantity(args["new_value"]) if args["new_value"] != 0 else 0
            if entry_kind == "sale":
                if state["discount_paise"] or state["payment_mode"] == "split":
                    raise ValueError("छूट या split वाले बिल का सुधार अभी समर्थित नहीं है। पूरी सही जानकारी अलग से बताइए।")
                paise(Decimal(str(value)) * Decimal(str(state["price_each"])))
            if entry_kind == "udhaar":
                if state["sale_id"] is not None:
                    raise ValueError("बिक्री से जुड़े उधार को अलग से नहीं बदल सकती। संबंधित बिक्री बताइए।")
                buyer = session.get(Customer, state["customer_id"])
                delta = value - paise(state["amount"])
                adjusted = paise(max(buyer.udhaar_balance, 0)) + (delta if state["kind"] == "given" else -delta)
                if adjusted < 0:
                    raise ValueError("सुधारी हुई वापसी बकाया से ज़्यादा होगी। सही रकम बताइए।")
        elif entry_kind != "sale" or state["payment_mode"] not in ("cash", "upi") or args["payment_mode"] not in ("cash", "upi"):
            raise ValueError("केवल नकद या UPI की बिक्री का भुगतान तरीका बदल सकती हूँ।")
        if state.get("customer_id"):
            buyer = session.get(Customer, state["customer_id"])
            snapshot[f"customer:{buyer.id}"] = {"name": buyer.name, "balance": buyer.udhaar_balance}
        if state.get("item_id"):
            item = session.get(Item, state["item_id"])
            snapshot[f"item:{item.id}"] = {"price": item.price, "stock": item.stock, "name": item.name, "unit": item.unit}
        label = state.get("description") or state.get("customer_name") or (item.name if state.get("item_id") else args["entry_id"])
        previous = state.get("quantity", state.get("amount", state.get("amount_paise", 0) / 100))
        payload["label"] = label
        payload["previous"] = previous
        risks.append("पुरानी एंट्री में सुधार")
    elif kind == "customer":
        payload = {"name": args["name"].strip()}
        if not payload["name"]:
            raise ValueError("ग्राहक का नाम बताइए।")
        risks.append("नया ग्राहक")
    elif kind == "item":
        name, name_en, unit = (args[key].strip() for key in ("name", "name_en", "unit"))
        if not (name and name_en and unit):
            raise ValueError(f"{name} का पूरा नाम और इकाई बताइए।")
        payload = {"name": name, "name_en": name_en, "unit": unit, "price_paise": paise(args["price"], positive=True),
                   "quantity": quantity(args["quantity"]) if args.get("quantity") else 0}
        risks.append("नया सामान")
    elif kind == "price":
        item = records.find_item(session, args["item"])
        if item is None:
            return None, None, None, records.unknown_item(session, args["item"])
        price = paise(args["new_price"], positive=True)
        payload = {"item_id": item.id, "item": item.name, "new_price_paise": price}
        snapshot[f"item:{item.id}"] = {"price": item.price, "stock": item.stock, "name": item.name, "unit": item.unit}
        risks.append("कैटलॉग की कीमत बदलना")
    else:
        raise ValueError("Unknown ledger operation")
    return payload, snapshot, risks, None


def stock_short(short):
    """The question when a sale is bigger than the stock: how many were there before it."""
    asks = []
    for item, sold, counted in short:
        said = f"{item.stock:g} {item.unit} ही लिखे हैं" if counted is None else f"आपने {counted:g} {item.unit} बताए"
        asks.append(f"{item.name} की बिक्री {sold:g} {item.unit} की है, पर स्टॉक में {said}। "
                    f"बिक्री से पहले स्टॉक में कितने {item.unit} {item.name} थे?")
    return rejected("stock_short", " ".join(asks), items=[item.name for item, *_ in short],
                    next="The shop code asks the owner how many were in stock before this sale. When they answer, call "
                         "record_bill again with the same bill, setting stock_before on that item to their number.")


PAID = {"cash": "नकद", "upi": "यूपीआई से", "udhaar": "उधार"}


def rupees(paise):
    return f"{paise / 100:g} रुपये"


def describe(kind, payload, *, full=True):
    """What kiro reads back before saving: plain spoken Hindi, since the voice reads symbols like ₹ or @ aloud."""
    if kind == "customer":
        return f"{payload['name']} नए ग्राहक हैं। उन्हें जोड़ दूँ?"
    if kind == "item":
        text = f"{payload['name']} नया सामान है, {rupees(payload['price_paise'])} प्रति {payload['unit']}।"
        return text + (f" जोड़कर {payload['quantity']:g} {payload['unit']} स्टॉक में लिख दूँ?" if payload["quantity"] else " इसे जोड़ दूँ?")
    if kind in ("bill", "delivery"):
        lines = payload["items"]
        if not full:
            text = f"{len(lines)} सामान"
        elif kind == "bill":
            text = ", ".join(f"{amount_of(line['quantity'], line['unit'])} {line['item']} {rupees(line['gross_paise'])}" for line in lines)
        else:
            text = ", ".join(f"{amount_of(line['quantity'], line['unit'])} {line['item']}" for line in lines)
        if kind == "delivery":
            return f"{text} स्टॉक में आए।"
        counts = "".join(f"स्टॉक में {line['item']} {line['counted']:g} {line['unit']} थे, रिकॉर्ड में {line['recorded']:g} "
                         f"लिखे थे, उसे {line['counted']:g} कर दूँगी। " for line in lines if "counted" in line)
        text = counts + text
        paid = [f"{rupees(value)} {PAID[mode]}" for mode, value in payload["payments"].items() if value]
        how = PAID[next(mode for mode, value in payload["payments"].items() if value)] if len(paid) == 1 \
            else "जिसमें " + ", ".join(paid[:-1]) + " और " + paid[-1]
        text = f"{text}, कुल {rupees(payload['total_paise'])} {how}"
        if payload["discount_paise"]:
            text += f", {rupees(payload['discount_paise'])} की छूट के बाद"
        if payload["customer"]:
            text += f", {payload['customer']} के नाम"
        warnings = payload.get("warnings", [])
        return text + "।" + (" ध्यान दीजिए, " + ", ".join(warnings) + "।" if warnings else "")
    if kind == "credit":
        return f"{payload['customer']} को {rupees(payload['amount_paise'])} नया उधार देना है।"
    if kind == "repayment":
        return f"{payload['customer']} ने पुराना उधार {rupees(payload['amount_paise'])} वापस किया।"
    if kind == "expense":
        return f"{payload['description']} का {rupees(payload['amount_paise'])} खर्च, {PAID[payload['payment_mode']]}।"
    if kind == "price":
        return f"{payload['item']} की नई कीमत {rupees(payload['new_price_paise'])}।"
    if kind == "payment_correction":
        return f"{payload['label']} का भुगतान {PAID[payload['payment_mode']]} करना है।"
    return f"{payload['label']} की {payload['previous']:g} से सही {'रकम' if payload['entry_id'].startswith(('udhaar-', 'expense-')) else 'मात्रा'} {payload['new_value']:g} करनी है।"


CONFIRM = "सही है तो हाँ बोलिए, मैं सेव कर दूँगी।"


def owed(kind, payload):
    """What goes on a new customer's udhaar, said in the question so a wrong amount can be heard."""
    if kind == "bill":
        items = ", ".join(f"{amount_of(line['quantity'], line['unit'])} {line['item']}" for line in payload["items"])
        return f"{items} के {rupees(payload['payments']['udhaar'])}"
    return rupees(payload["amount_paise"])


def readback(kind, payload, risks=None, *, full=True):
    """What kiro reads before saving. If the only question is a new customer, that is all it asks, with the
    amount: "यश नए ग्राहक हैं। उन्हें जोड़कर 2 बोतल बिसलेरी के 40 रुपये उधार लिख दूँ?"."""
    if payload.get("new_customer") and (risks is None or risks == ["नया ग्राहक"]):
        return f"{payload['new_customer']} नए ग्राहक हैं। उन्हें जोड़कर {owed(kind, payload)} उधार लिख दूँ?"
    text = describe(kind, payload, full=full)
    return f"{payload['new_customer']} नए ग्राहक हैं। {text}" if payload.get("new_customer") else text


def fresh_readback(draft):
    """Read a waiting entry again from its stored payload, keeping a new-customer question as it was asked."""
    return draft.readback if draft.readback.endswith("?") else readback(draft.kind, json.loads(draft.payload))


def prompt(draft):
    if draft.readback.endswith("?"):
        return draft.readback
    return draft.readback + (" पूरी सूची पढ़कर सुनाऊँ?" if not draft.expanded else " " + CONFIRM)


def current_snapshot(session, expected, kind=None, payload=None):
    current = {}
    for key in expected:
        if key == "entry":
            current[key] = entry_snapshot(session, payload["entry_id"])
            continue
        entity, number = key.split(":")
        row = session.get(Item if entity == "item" else Customer, int(number))
        if row is None:
            current[key] = None
        elif entity == "item":
            current[key] = {"price": row.price, "stock": row.stock, "name": row.name, "unit": row.unit}
        else:
            current[key] = {"name": row.name, "balance": row.udhaar_balance}
    return current


def added_customer(session, name):
    """The customer the owner just agreed to add (or the same name, if it was added in the meantime)."""
    buyer = session.scalar(select(Customer).where(Customer.name == name))
    if buyer is None:
        buyer = Customer(name=name)
        session.add(buyer)
        session.flush()
    return buyer.id


def apply(session, kind, payload):
    if kind == "customer":
        added_customer(session, payload["name"])
        return {"status": "saved", "type": "new_customer", "customer": payload["name"]}
    if kind == "item":
        item = records.find_item(session, payload["name"]) or records.find_item(session, payload["name_en"])
        if item is None:
            item = Item(name=payload["name"], name_en=payload["name_en"], unit=payload["unit"], price=payload["price_paise"] / 100,
                        stock=0, low_stock_limit=settings["low_stock_limit"], large_quantity_limit=settings["large_quantity_limit"])
            session.add(item)
        result = {"status": "saved", "type": "new_item", "item": item.name, "unit": item.unit, "price": records.num(item.price)}
        if payload["quantity"]:
            item.stock += payload["quantity"]
            row = StockEntry(item=item, quantity=payload["quantity"])
            session.add(row)
            session.flush()
            result |= {"entry_id": f"stock-{row.id}", "quantity": records.num(row.quantity), "stock_now": records.num(item.stock)}
        return result
    if payload.get("new_customer"):
        payload = {**payload, "customer_id": added_customer(session, payload["new_customer"])}
    if kind in ("bill", "delivery"):
        results = []
        remaining = dict(payload.get("payments", {}))
        discount_left = payload.get("discount_paise", 0)
        for index, line in enumerate(payload["items"]):
            item = session.get(Item, line["item_id"])
            before = item.stock
            if kind == "delivery":
                item.stock += line["quantity"]
                row = StockEntry(item=item, quantity=line["quantity"])
                session.add(row)
                session.flush()
                results.append({"status": "saved", "type": "stock_in", "entry_id": f"stock-{row.id}", "item": item.name,
                                "quantity": records.num(row.quantity), "unit": item.unit, "stock_now": records.num(item.stock)})
                continue
            if "counted" in line:
                count = StockCount(item=item, recorded=item.stock, counted=line["counted"])
                item.stock = line["counted"]
                session.add(count)
                session.flush()
                results.append({"status": "saved", "type": "stock_count", "entry_id": f"count-{count.id}", "item": item.name,
                                "unit": item.unit, "recorded": records.num(count.recorded), "counted": records.num(count.counted)})
                before = item.stock
            # Allocate discounts and payments in paise; the final line absorbs remainders.
            last = index == len(payload["items"]) - 1
            discount = discount_left if last else payload["discount_paise"] * line["gross_paise"] // (payload["total_paise"] + payload["discount_paise"])
            discount_left -= discount
            net = line["gross_paise"] - discount
            allocations, left = {}, net
            for mode in ("cash", "upi", "udhaar"):
                allocations[mode] = min(remaining[mode], left)
                remaining[mode] -= allocations[mode]
                left -= allocations[mode]
            mode = "split" if allocations["cash"] and allocations["upi"] else "cash" if allocations["cash"] else "upi" if allocations["upi"] else "udhaar"
            buyer = session.get(Customer, payload["customer_id"]) if payload["customer_id"] else None
            row = Sale(item=item, quantity=line["quantity"], price_each=line["price_paise"] / 100,
                       gross_paise=line["gross_paise"],
                       discount_paise=discount, cash_paise=allocations["cash"], upi_paise=allocations["upi"],
                       udhaar_amount=allocations["udhaar"] / 100, payment_mode=mode,
                       customer=buyer, customer_name=buyer.name if buyer else None)
            item.stock -= line["quantity"]
            session.add(row)
            session.flush()
            if allocations["udhaar"]:
                session.add(UdhaarEntry(customer=buyer, customer_name=buyer.name, kind="given", amount=allocations["udhaar"] / 100, sale=row))
                records.refresh_udhaar(session, buyer)
            results.append({"status": "saved", "type": "sale", "entry_id": f"sale-{row.id}", "item": item.name,
                            "quantity": records.num(row.quantity), "unit": item.unit, "price_each": row.price_each,
                            "total": net / 100, "cash": allocations["cash"] / 100, "upi": allocations["upi"] / 100,
                            "udhaar_amount": row.udhaar_amount, "paid_now": (net - allocations["udhaar"]) / 100,
                            "payment_mode": mode, "customer": row.customer_name,
                            "stock_now": records.num(item.stock), "alerts": records.stock_alerts(item, before),
                            **({"customer_owes_now": records.num(buyer.udhaar_balance)} if buyer else {})})
        return {"status": "saved", "type": kind, "entries": results}
    if kind in ("credit", "repayment"):
        buyer = session.get(Customer, payload["customer_id"])
        row = UdhaarEntry(customer=buyer, customer_name=buyer.name, kind="given" if kind == "credit" else "paid", amount=payload["amount_paise"] / 100)
        session.add(row)
        balance = records.refresh_udhaar(session, buyer)
        return {"status": "saved", "type": "udhaar_given" if kind == "credit" else "udhaar_paid", "entry_id": f"udhaar-{row.id}",
                "customer": buyer.name, "amount": row.amount, "customer_owes_now": records.num(balance)}
    if kind == "expense":
        row = Expense(**payload)
        session.add(row)
        session.flush()
        return {"status": "saved", "type": "expense", "entry_id": f"expense-{row.id}", "description": row.description,
                "amount": row.amount_paise / 100, "payment_mode": row.payment_mode}
    if kind == "price":
        item = session.get(Item, payload["item_id"])
        old = item.price
        item.price = payload["new_price_paise"] / 100
        return {"status": "saved", "type": "price_change", "item": item.name, "old_price": old, "new_price": item.price}
    if kind == "correction":
        return records.apply_correction(session, payload["entry_id"], payload["new_value"])
    return records.apply_payment_correction(session, payload["entry_id"], payload["payment_mode"])


def committed(session, draft):
    result = apply(session, draft.kind, json.loads(draft.payload))
    if result["status"] != "saved":
        raise ValueError(result.get("reason", "यह बदलाव सेव नहीं हुआ।"))
    draft.status, draft.committed_at = "committed", now()
    result |= {"transaction_id": draft.id}
    draft.result = dump(result)
    return result


def propose(kind, args, conversation, turn):
    if not conversation or not turn:
        return rejected("missing_request_id", "इस अनुरोध की पहचान नहीं मिली। फिर से कोशिश करें।")
    try:
        request_key = hashlib.sha256(dump([conversation, turn, kind, args]).encode()).hexdigest()
        with writing() as session:
            existing = session.scalar(select(LedgerDraft).where(LedgerDraft.request_key == request_key))
            if existing:
                return draft_result(existing)
            payload, snapshot, risks, error = prepare(session, kind, args)
            if kind == "customer":  # an udhaar entry for them already asks, and adds them on the same yes
                entry = next((draft for draft in pending(session, conversation)
                              if json.loads(draft.payload).get("new_customer", "").casefold() == payload["name"].casefold()), None)
                if entry:
                    return draft_result(entry)
            if error and error.get("reason") == "unknown_item" and kind == "bill":
                return wait_for_item(session, conversation, error, args)
            if error:
                return error
            # A revised proposal replaces prior unconfirmed work of the same kind.
            old = session.scalars(select(LedgerDraft).where(LedgerDraft.conversation == conversation,
                                  LedgerDraft.kind == kind, LedgerDraft.turn != turn, LedgerDraft.status == "pending")).all()
            for draft in old + same_name(session, conversation, kind, payload):
                draft.status = "superseded"
            if old:
                risks.append("बदला हुआ प्रस्ताव")
            expanded = not (kind in ("bill", "delivery") and len(payload["items"]) > CONFIRM_LINES)
            draft = LedgerDraft(id=uuid4().hex, request_key=request_key, conversation=conversation, turn=turn,
                                kind=kind, status="pending", payload=dump(payload), snapshot=dump(snapshot),
                                readback=readback(kind, payload, risks, full=expanded), readback_turn=turn, expanded=expanded,
                                expires_at=now() + timedelta(seconds=PENDING_SECONDS), auto_committed=not risks)
            session.add(draft)
            session.flush()
            if not risks:
                return committed(session, draft)
            return draft_result(draft) | {"risks": risks}
    except (ValueError, KeyError, TypeError) as error:
        return rejected("invalid_entry", str(error))


def same_name(session, conversation, kind, payload):
    """Waiting questions this proposal makes stale: the same new item asked again (now with its quantity), or a
    new customer that this udhaar entry adds anyway."""
    if kind == "item":
        name, field = payload["name"], "name"
    elif payload.get("new_customer"):
        name, field = payload["new_customer"], "name"
        kind = "customer"
    else:
        return []
    return [draft for draft in pending(session, conversation)
            if draft.kind == kind and json.loads(draft.payload)[field].casefold() == name.casefold()]


# Bills that wait for a new item, per conversation: {conversation: {item name: (args, time)}}. Once the owner's yes
# adds the item, the bill is proposed again by code, so it needs no second request.
waiting_bills: dict[str, dict[str, tuple[dict, float]]] = {}


def same_item(names, spoken):
    return best_match(spoken, dict.fromkeys(names, True)) is not None


def wait_for_item(session, conversation, error, args):
    waiting_bills.setdefault(conversation, {})[error["name"].casefold()] = (args, time.time())
    asked = next((draft for draft in pending(session, conversation) if draft.kind == "item"
                  and same_item([json.loads(draft.payload)["name"], json.loads(draft.payload)["name_en"]], error["name"])), None)
    if asked:  # its yes adds the item; this bill is then read back
        return draft_result(asked) | {"reason": "waits_for_new_item"}
    return error


def bills_after(added, conversation, turn):
    """Propose again the bills that were waiting for items the owner has just added."""
    results = []
    for name, (args, at) in list(waiting_bills.get(conversation, {}).items()):
        if time.time() - at > PENDING_SECONDS:
            del waiting_bills[conversation][name]
        elif any(same_item([item["item"], item["name_en"]], name) for item in added):
            del waiting_bills[conversation][name]
            results.append(propose("bill", args, conversation, turn) | {"bill": args})
    return results


def still_waiting(draft_ids):
    with records.Session() as session:
        return {draft.id for draft in session.scalars(select(LedgerDraft).where(LedgerDraft.id.in_(draft_ids),
                                                                                 LedgerDraft.status == "pending"))}


def draft_result(draft):
    if draft.status == "committed":
        return json.loads(draft.result) | {"duplicate": True}
    if draft.status == "pending":
        return {"status": "pending_confirmation", "draft_id": draft.id, "question": prompt(draft),
                "readback": draft.readback, "expires_at": draft.expires_at.isoformat()}
    return rejected("draft_inactive", "यह प्रस्ताव अब सक्रिय नहीं है। नई एंट्री साफ़ बताइए।", draft_id=draft.id)


def pending(session, conversation):
    rows = session.scalars(select(LedgerDraft).where(LedgerDraft.conversation == conversation,
        LedgerDraft.status == "pending").order_by(LedgerDraft.created_at, LedgerDraft.id)).all()
    active = []
    for draft in rows:
        if draft.expires_at <= now():
            draft.status = "expired"
        else:
            active.append(draft)
    return active


def waiting(conversation):
    """Whether any entry in this conversation waits for the owner's yes."""
    with records.Session() as session:
        return any(draft.expires_at > now() for draft in session.scalars(select(LedgerDraft).where(
            LedgerDraft.conversation == conversation, LedgerDraft.status == "pending")))


def mark_delivered(conversation, turn):
    """Called only once the response has been successfully sent through TTS."""
    with writing() as session:
        for draft in pending(session, conversation):
            if draft.readback_turn == turn:
                draft.delivered = True


def respond(conversation, turn, action):
    """Carries out the owner's reply to the entries waiting for a yes, as Prism read it (agent/router.py): yes saves
    the entries kiro just read out, no cancels them, wait parks them, repeat reads them out again. set_aside: the
    owner said something new instead, so the entries are read out again before a later yes counts.
    None means nothing to say: the turn goes on to the agent."""
    with writing() as session:
        drafts = pending(session, conversation)
        if action == "set_aside":
            for draft in drafts:
                draft.delivered = False
            return None
        if not drafts:
            return rejected("no_pending_draft", "अभी कुछ भी पक्का करने के लिए बाकी नहीं है। बताइए, क्या लिखना है?") \
                if action in ("yes", "repeat") else None
        # A yes or no answers the entries kiro just read out in full; others still waiting are asked about next.
        heard = [draft for draft in drafts if draft.expanded and draft.delivered and draft.readback_turn != turn]
        waiting = [draft for draft in drafts if draft not in heard]
        if action == "no" and heard and waiting:
            for draft in heard:
                draft.status = "cancelled"
            return {"status": "deferred", "question": "ठीक है, वह एंट्री नहीं लिखी। " + ask_again(waiting, turn),
                    "draft_ids": [d.id for d in heard]}
        if action in ("no", "wait"):
            for draft in drafts:
                draft.status = "cancelled" if action == "no" else "parked"
            return {"status": "deferred", "question": "ठीक है, बहीखाते में कुछ नहीं बदला। बाद में पूरी जानकारी देकर एंट्री कर सकते हैं।", "draft_ids": [d.id for d in drafts]}
        if action == "repeat" or not heard:
            for draft in drafts:
                draft.expanded, draft.delivered, draft.readback_turn = True, False, turn
                draft.readback = fresh_readback(draft)
            return {"status": "pending_confirmation", "question": " ".join(prompt(d) for d in drafts), "draft_ids": [d.id for d in drafts]}
        # Check every proposal before applying any of them.
        for draft in heard:
            payload, expected = json.loads(draft.payload), json.loads(draft.snapshot)
            if current_snapshot(session, expected, draft.kind, payload) != expected:
                for row in heard:
                    row.status = "stale"
                return rejected("stale_draft", "स्टॉक, कीमत या खाते का रिकॉर्ड बदल गया है। एंट्री फिर से बताइए ताकि नया हिसाब पढ़ सकूँ।")
        results = [committed(session, draft) for draft in heard]
        result = {"status": "saved", "type": "confirmation", "entries": results,
                  **({"next": "एक और एंट्री बाकी है। " + ask_again(waiting, turn)} if waiting else {})}
    added = [{"item": entry["item"], "name_en": json.loads(draft.payload)["name_en"]}
             for draft, entry in zip(heard, results) if entry["type"] == "new_item"]
    return result | ({"followups": bills_after(added, conversation, turn)} if added else {})


def ask_again(drafts, turn):
    """Read entries that are still waiting back in full, so the owner's next yes or no is about them."""
    for draft in drafts:
        draft.expanded, draft.delivered, draft.readback_turn = True, False, turn
        draft.readback = fresh_readback(draft)
    text = " ".join(draft.readback for draft in drafts)
    return text if text.endswith("?") else text + (" ये भी सेव कर दूँ?" if len(drafts) > 1 else " यह भी सेव कर दूँ?")


def undo(conversation):
    with writing() as session:
        draft = session.scalar(select(LedgerDraft).where(LedgerDraft.conversation == conversation,
            LedgerDraft.status.in_(("committed", "undone"))).order_by(LedgerDraft.committed_at.desc(), LedgerDraft.id.desc()).limit(1))
        if draft is None:
            return rejected("nothing_to_undo", "इस बातचीत में कोई सेव की हुई एंट्री नहीं मिली।")
        if draft.status == "undone":
            return {"status": "undone", "transaction_id": draft.id, "question": "यह एंट्री पहले ही हटा दी गई है।"}
        if not draft.auto_committed or (now() - draft.committed_at).total_seconds() > UNDO_SECONDS:
            return rejected("undo_unavailable", "तुरंत Undo की दो मिनट की अवधि खत्म है या एंट्री पुष्टि से सेव हुई थी। कौन सा सुधार करना है?")
        result = json.loads(draft.result)
        entries = result.get("entries", [result])
        # Reject undo if any receipt was modified after it was saved.
        for receipt in entries:
            try:
                state = entry_snapshot(session, receipt["entry_id"])
            except ValueError:
                return rejected("entry_changed", "यह एंट्री बाद में हटाई या बदली गई थी। कौन सा सुधार करना है?")
            if receipt["type"] == "sale" and (state["quantity"] != receipt["quantity"] or
                state["price_each"] != receipt["price_each"] or state["cash_paise"] != paise(receipt["cash"]) or
                state["upi_paise"] != paise(receipt["upi"]) or state["udhaar_amount"] != receipt["udhaar_amount"] or state["discount_paise"] != 0):
                return rejected("entry_changed", "यह एंट्री बाद में बदली गई थी। कौन सा सुधार करना है?")
            if receipt["type"] == "stock_in" and (state["quantity"] != receipt["quantity"] or session.get(Item, state["item_id"]).stock < state["quantity"]):
                return rejected("entry_changed", "यह स्टॉक एंट्री बाद में बदली गई थी। सही मात्रा बताइए।")
            if receipt["type"] == "expense" and (state["amount_paise"] != paise(receipt["amount"]) or state["payment_mode"] != receipt["payment_mode"]):
                return rejected("entry_changed", "यह खर्च बाद में बदला गया था। सही रकम बताइए।")
        for receipt in entries:
            kind, _, number = receipt["entry_id"].partition("-")
            row = session.get(records.ENTRY_KINDS[kind], int(number))
            if kind in ("sale", "stock"):
                row.item.stock += row.quantity if kind == "sale" else -row.quantity
            session.delete(row)
        draft.status = "undone"
        return {"status": "undone", "transaction_id": draft.id, "question": "ठीक है, पिछली एंट्री हटा दी और उसका स्टॉक वापस ठीक कर दिया।"}
