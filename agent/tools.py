"""Scoped ledger tools. Python validates writes and owns pending confirmations.

New customer/item creation retains its separate explicit-name confirmation.
"""
import json
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from store import records, transactions
from store.customers import customer_matches, customer_error
from agent.payment_validation import validate_payments
from store.names import mentioned

def as_json(result: dict) -> str:
    return json.dumps(result, ensure_ascii=False)


def ids(config: RunnableConfig) -> tuple[str, str]:
    settings = config.get("configurable", {})
    return settings.get("thread_id", ""), settings.get("turn", "")


class BillItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item: str
    quantity: float | None = Field(default=None, gt=0, allow_inf_nan=False,
        description="How many, as the owner said it, in the unit they said. Null when they said a rupee value instead")
    unit: str | None = Field(default=None,
        description="The unit the owner said with the quantity (ग्राम, किलो, ml, लीटर, पैकेट...), or null. The shop code converts it")
    rupees: float | None = Field(default=None, gt=0, allow_inf_nan=False,
        description="When the owner said how much money's worth of this item ('₹30 के चावल'): those rupees, with quantity null")
    price_each: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    stock_before: float | None = Field(default=None, ge=0, allow_inf_nan=False,
        description="Only when kiro asked how many were in stock before this sale: the number the owner answered")


class DeliveryItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item: str
    quantity: float = Field(gt=0, allow_inf_nan=False)
    unit: str | None = Field(default=None,
        description="The unit the owner said with the quantity (ग्राम, किलो, ml, लीटर, पैकेट...), or null. The shop code converts it")


def propose(kind: str, arguments: dict, config: RunnableConfig) -> str:
    conversation, turn = ids(config)
    return as_json(transactions.propose(kind, arguments, conversation, turn))


class BillPayment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    method: Literal["cash", "upi", "udhaar"]
    amount: float | None = Field(default=None, gt=0, allow_inf_nan=False,
                                 description="Rupees the owner said; null means the rest of the bill")
    quote: str = Field(description="The owner's exact short words for this payment, copied from their sentence, "
                                   "not from these examples: '200 UPI' when they said 200 UPI, 'उधार' when they said उधार")


@tool
def record_bill(items: list[BillItem], payments: list[BillPayment], customer: str | None,
                config: RunnableConfig, discount: float = 0,
                bill_total: float | None = None, more_to_save: bool = False) -> str:
    """Record items the owner sold: one call with every item of the bill.
    items: each item as named in Known items, with its quantity and the unit the owner said ("250 ग्राम" is quantity 250,
      unit ग्राम; the shop code converts), or with rupees when the owner said a money's worth ("₹30 के चावल": rupees 30,
      quantity null). price_each only if the owner said a different price per unit.
    payments: only what the owner actually said about payment. Nothing said means payments=[] and the sale is cash.
      Each entry is {method: cash|upi|udhaar, amount in rupees, quote: the owner's exact short words for it}.
      A method said without an amount ("सब उधार पे") is one entry with amount=null, meaning the rest of the bill.
      If only part of the payment was stated ("200 UPI"), list just that part; the shop code asks about the rest.
    customer: the buyer's name only when some of the bill is on udhaar. Otherwise null: shopkeepers don't
      know most buyers' names. Items given on udhaar go here, never through add_udhaar.
    bill_total / discount: only if the owner stated them.
    more_to_save: true if the request has another write after this bill (e.g. a repayment), else false."""
    for line in items:
        if (line.quantity is None) == (line.rupees is None):
            return as_json({"status": "invalid_tool_call", "reason": "quantity_or_rupees",
                            "next": f"Give {line.item} either a quantity or rupees, not both and not neither."})
    source = config.get("configurable", {}).get("source_text", config.get("configurable", {}).get("owner_text", ""))
    for line in items:
        worth = rupee_worth(source, line.item)
        if worth is not None and line.rupees is None:  # "₹30 के चावल" once went in as 1 किलो, ₹60
            return as_json({"status": "invalid_tool_call", "reason": "rupee_value_as_quantity",
                            "next": f"The owner said ₹{worth:g} worth of {line.item}, not a quantity: send that line with "
                                    f"rupees={worth:g} and quantity=null."})
    methods = [payment.method for payment in payments]
    if len(methods) != len(set(methods)):
        return as_json(transactions.rejected("duplicate_payment_method", "एक भुगतान तरीके की रकम जोड़कर बताइए।"))
    if sum(payment.amount is None for payment in payments) > 1:
        return as_json({"status": "invalid_tool_call", "reason": "several_unstated_amounts",
                        "next": "Only one payment may have amount=null (the rest of the bill). Use ask_clarification with reason amount."})
    allocations = {method: None for method in ("cash", "upi", "udhaar")}
    quotes = {}
    for payment in payments:
        allocations[payment.method] = "rest" if payment.amount is None else payment.amount
        quotes[payment.method] = payment.quote
    arguments = {"items": [item.model_dump() for item in items], **allocations,
                 "customer": customer, "discount": discount, "bill_total": bill_total}
    try:
        catalogue, _ = records.shop_names()
        others = [name for item in catalogue for name in (item.name, item.name_en)
                  if not any(mentioned(line.item, item.name) or mentioned(line.item, item.name_en) for line in items)]
        error, risks = validate_payments(arguments, quotes, source, others)
    except ValueError as error:
        return as_json(transactions.rejected("invalid_payment", str(error)))
    if error:
        return as_json(error)
    arguments["confirmation_reasons"] = risks
    return propose("bill", arguments, config)


@tool
def record_delivery(items: list[DeliveryItem], config: RunnableConfig, more_to_save: bool = False) -> str:
    """Record stock that a supplier delivered: one call with every item of the delivery.
    Not for items the owner sold (that is the sales specialist's record_bill) and not for expenses."""
    result = json.loads(propose("delivery", {"items": [item.model_dump() for item in items]}, config))
    if result.get("reason") == "unknown_item" and not result["similar"]:  # nothing it could be mistaken for
        return as_json({"status": "invalid_tool_call", "reason": "new_item",
                        "next": f"{result['name']} is not in Known items. Add it with add_item, putting this delivery's "
                                "quantity in add_item's quantity, instead of record_delivery."})
    return as_json(result)


# "₹30 के चावल", "30 रुपये का आटा": a money's worth of an item, not a quantity of it
RUPEE_WORTH = re.compile(r"(?:₹\s*(\d+(?:\.\d+)?)|(\d+(?:\.\d+)?)\s*(?:रुपए|रुपये|रूपए|रूपये|रुपया|rupees?|rupaye|rs\.?))"
                         r"\s*(?:के|का|की|ka|ke|ki)(?=\s|$)", re.IGNORECASE)


def rupee_worth(source: str, item: str):
    """The rupees the owner said this item was worth, when they named it right after "₹N के"."""
    for match in RUPEE_WORTH.finditer(source):
        after = " ".join(source[match.end():].split()[:3])
        if mentioned(after, item):
            return float(match.group(1) or match.group(2))
    return None


def counted_item(source: str, amount: float):
    """The item an amount counts, when every time the owner said that number an item name follows it
    ("यश के नाम पे 2 Bisleri उधार" → Bisleri): then it's a quantity, not rupees."""
    words = source.split()
    found = []
    for index, word in enumerate(words):
        number = re.fullmatch(r"\d+(?:\.\d+)?", word.strip("₹,.।"))
        if not number or float(number.group()) != float(amount):
            continue
        after = " ".join(words[index + 1:index + 4])
        item = next((item.name for item in records.shop_names()[0]
                     if mentioned(after, item.name) or mentioned(after, item.name_en)), None)
        if item is None:
            return None  # said once as money: the amount stands
        found.append(item)
    return found[0] if found else None


@tool
def add_udhaar(customer: str, amount: float, more_to_save: bool, config: RunnableConfig) -> str:
    """New udhaar given to a named customer as money, with no items ("Sharma ji ko 500 udhaar diye").
    Items given on udhaar use record_bill. Money coming back uses udhaar_paid.
    more_to_save: true if the request has another write after this one, else false."""
    source = config.get("configurable", {}).get("source_text", config.get("configurable", {}).get("owner_text", ""))
    item = counted_item(source, amount)
    if item:  # "2 Bisleri उधार" once went in as ₹2 of udhaar
        return as_json({"status": "invalid_tool_call", "reason": "amount_is_a_quantity",
                        "next": f"{amount:g} is how many {item} the owner said, not rupees. Items given on udhaar go in "
                                f"record_bill: items=[{{item: {item}, quantity: {amount:g}}}], customer={customer}, "
                                "payments=[{method: udhaar, amount: null, quote: the owner's words}]."})
    return propose("credit", {"customer": customer, "amount": amount}, config)


@tool
def udhaar_paid(customer: str, amount: float, more_to_save: bool, config: RunnableConfig) -> str:
    """A named customer paying back old udhaar ("wapas kiye", "lautaye", "chuka diye", "jama kiye").
    amount: the rupees the owner said.
    more_to_save: true if the request has another write after this one, else false."""
    return propose("repayment", {"customer": customer, "amount": amount}, config)


@tool
def add_customer(name: str, config: RunnableConfig) -> str:
    """Open an account for a new customer when the owner asks for only that ("<customer> का नया खाता बनाओ").
    Udhaar for a new customer goes straight to record_bill or add_udhaar: that entry adds them.
    Keep the name exactly as the owner said it. The shop code asks the owner to confirm and saves on their yes."""
    if name.strip().casefold() in ("", "null", "none", "unknown"):
        return as_json({"status": "invalid_tool_call", "reason": "Anonymous sales do not need add_customer. Call record_bill with customer=null."})
    if not mentioned(config.get("configurable", {}).get("source_text", config.get("configurable", {}).get("owner_text", "")), name):
        return as_json({"status": "invalid_tool_call", "reason": "customer_not_named",
                        "next": f"The owner did not name {name} in this request. Do not create customers from earlier turns. "
                                "Anonymous sales use record_bill with customer=null."})
    with records.Session() as session:
        matches = customer_matches(session, name)
        if len(matches) > 1:
            return as_json(customer_error(matches, name))
        if matches:
            return as_json({"status": "invalid_tool_call", "reason": "customer_already_exists",
                            "next": f"Customer {matches[0].name} already exists. Use record_bill with this customer, payments and ALL items; do not add_customer again."})
    return propose("customer", {"name": name}, config)


@tool
def add_item(name: str, name_en: str, unit: str, price: float, config: RunnableConfig, quantity: float = 0) -> str:
    """Add an item that is not in Known items, with the stock that came in now. One call; the shop code asks the
    owner to confirm and saves it on their yes.
    name: in Devanagari, as the owner said it (if they correct it, the corrected name); name_en: the same in English;
    unit: पैकेट, किलो, लीटर, पीस or बोतल; price: selling price per unit in rupees as the owner said it;
    quantity: how many came in now, or 0 when the owner is only adding it to the list."""
    with records.Session() as session:
        existing = records.find_item(session, name) or records.find_item(session, name_en)
        if existing is not None:
            return as_json({"status": "invalid_tool_call", "reason": "item_already_exists",
                            "next": f"Item {existing.name} already exists. For supplier stock call record_delivery with its name and quantity; never add_item again. Sales belong to sales specialist."})
    try:
        transactions.paise(price, positive=True)
    except ValueError:
        return as_json(transactions.rejected("missing_price", f"{name} किस दाम पर बेचना है, और पीस, पैकेट या किलो के हिसाब से?"))
    return propose("item", {"name": name, "name_en": name_en, "unit": unit, "price": price, "quantity": quantity}, config)


@tool
def update_price(item: str, new_price: float, more_to_save: bool, config: RunnableConfig) -> str:
    """Change an item's selling price per unit, in rupees ("Maggi ka daam 16 kar do").
    more_to_save: true if the request has another write after this one, else false."""
    return propose("price", {"item": item, "new_price": new_price}, config)


@tool
def correct_payment_mode(entry_id: str, payment_mode: Literal["cash", "upi"], config: RunnableConfig) -> str:
    """Switch a recent sale between cash and UPI ("nahi wo UPI tha"). entry_id: its sale-* receipt ID."""
    return propose("payment_correction", {"entry_id": entry_id, "payment_mode": payment_mode}, config)


@tool
def correct_entry(entry_id: str, new_value: float, more_to_save: bool, config: RunnableConfig) -> str:
    """Fix a recent entry using its receipt ID from Earlier saved receipts (sale-*, stock-*, udhaar-*, expense-*).
    new_value: the right quantity for sale/stock, or rupees for udhaar/expense; 0 removes the entry.
    If no receipt clearly matches what the owner means, ask which entry instead.
    more_to_save: true if the request has another write after this one, else false."""
    return propose("correction", {"entry_id": entry_id, "new_value": new_value}, config)


@tool
def check_stock(item: str | None = None) -> str:
    """How much of an item is in stock (and its price). Without an item: all stock, and which items are low."""
    return as_json(records.check_stock(item))


@tool
def restock_list() -> str:
    """What to order: every item below its low-stock limit, with how many to order to bring it back up to the limit."""
    return as_json(records.restock_list())


@tool
def udhaar_list(customer: str | None = None) -> str:
    """How much udhaar a customer owes. Without a customer: everyone with udhaar pending, and the total."""
    return as_json(records.udhaar_list(customer))


@tool
def today_sales() -> str:
    """Every sale today, one by one: what was sold, to whom, how much, and how it was paid ("aaj kisko kya becha")."""
    return as_json(records.today_sales())


@tool
def today_summary() -> str:
    """Today's summary: sales and their total, stock that came in, udhaar given and paid back, low-stock items."""
    return as_json(records.today_summary())
