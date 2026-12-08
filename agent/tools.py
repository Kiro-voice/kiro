"""Scoped ledger tools. Python validates writes and owns pending confirmations.

New customer/item creation retains its separate explicit-name confirmation.
"""
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from store import records, transactions
from store.customers import customer_matches, customer_error
from agent.payment_validation import validate_payments
from store.names import SAME_ABOVE, mentioned, similarity

# Names kiro has to ask about, per conversation: {conversation: {("customer" | "item", name): turn}}
asked_about: dict[str, dict[tuple[str, str], str]] = {}


def as_json(result: dict) -> str:
    return json.dumps(result, ensure_ascii=False)


def ids(config: RunnableConfig) -> tuple[str, str]:
    settings = config.get("configurable", {})
    return settings.get("thread_id", ""), settings.get("turn", "")


def explicit_yes(config: RunnableConfig) -> bool:
    if not config.get("configurable", {}).get("allow_confirmation", False):
        return False
    return transactions.is_yes(transactions.control_text(config.get("configurable", {}).get("owner_text", "")))


def note_unknown(result: dict, config: RunnableConfig) -> dict:
    """Remembers names a save couldn't find, so a later add_customer / add_item for them is allowed."""
    if result.get("reason") in ("unknown_customer", "unknown_item"):
        conversation, turn = ids(config)
        kind = "customer" if result["reason"] == "unknown_customer" else "item"
        asked_about.setdefault(conversation, {})[(kind, result["name"])] = turn
    return result


def confirmed(kind: str, name: str, config: RunnableConfig) -> bool:
    """A prior question plus an explicit affirmative owner reply, not just any later message."""
    conversation, turn = ids(config)
    asked = asked_about.setdefault(conversation, {})
    for (asked_kind, asked_name), asked_turn in asked.items():
        if asked_kind == kind and asked_turn != turn and similarity(name, asked_name) >= SAME_ABOVE and explicit_yes(config):
            return True
    asked[(kind, name)] = turn  # now it has been asked about; a yes in his next turn makes it count
    return False


def needs_yes(kind: str, name: str, question: str) -> str:
    return as_json({"status": "not_saved", "reason": "needs_confirmation", "name": name, "question": question,
                    "next": f"Ask the shopkeeper to confirm {name} is a new {kind}. Only after he says yes "
                            f"(in his next message) call add_{kind} again."})


class BillItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item: str
    quantity: float = Field(gt=0, allow_inf_nan=False)
    price_each: float | None = Field(default=None, gt=0, allow_inf_nan=False)


class DeliveryItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item: str
    quantity: float = Field(gt=0, allow_inf_nan=False)


def propose(kind: str, arguments: dict, config: RunnableConfig) -> str:
    conversation, turn = ids(config)
    return as_json(note_unknown(transactions.propose(kind, arguments, conversation, turn), config))


class BillPayment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    method: Literal["cash", "upi", "udhaar"]
    amount: float | None = Field(default=None, gt=0, allow_inf_nan=False,
                                 description="Rupees the owner said; null means the rest of the bill")
    quote: str = Field(description="The owner's exact short words for this payment, e.g. '200 UPI' or 'उधार पे'")


@tool
def record_bill(items: list[BillItem], payments: list[BillPayment], customer: str | None,
                config: RunnableConfig, discount: float = 0,
                bill_total: float | None = None, more_to_save: bool = False) -> str:
    """Record items the owner sold: one call with every item of the bill.
    items: each item as named in Known items, with its quantity; price_each only if the owner said a different price.
    payments: only what the owner actually said about payment. Nothing said means payments=[] and the sale is cash.
      Each entry is {method: cash|upi|udhaar, amount in rupees, quote: the owner's exact short words for it}.
      A method said without an amount ("सब उधार पे") is one entry with amount=null, meaning the rest of the bill.
      If only part of the payment was stated ("200 UPI"), list just that part; the shop code asks about the rest.
    customer: the buyer's name only when some of the bill is on udhaar. Otherwise null: shopkeepers don't
      know most buyers' names. Items given on udhaar go here, never through add_udhaar.
    bill_total / discount: only if the owner stated them.
    more_to_save: true if the request has another write after this bill (e.g. a repayment), else false."""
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
    source = config.get("configurable", {}).get("source_text", config.get("configurable", {}).get("owner_text", ""))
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
    return propose("delivery", {"items": [item.model_dump() for item in items]}, config)


@tool
def add_udhaar(customer: str, amount: float, more_to_save: bool, config: RunnableConfig) -> str:
    """New udhaar given to a named customer as money, with no items ("Sharma ji ko 500 udhaar diye").
    Items given on udhaar use record_bill. Money coming back uses udhaar_paid.
    more_to_save: true if the request has another write after this one, else false."""
    return propose("credit", {"customer": customer, "amount": amount}, config)


@tool
def udhaar_paid(customer: str, amount: float, more_to_save: bool, config: RunnableConfig) -> str:
    """A named customer paying back old udhaar ("wapas kiye", "lautaye", "chuka diye", "jama kiye").
    amount: the rupees the owner said.
    more_to_save: true if the request has another write after this one, else false."""
    return propose("repayment", {"customer": customer, "amount": amount}, config)


@tool
def add_customer(name: str, config: RunnableConfig) -> str:
    """Add a customer the owner names who is not in the customer list, for udhaar or a repayment.
    The first call asks the owner to confirm; call it again with the same name after the owner says yes.
    Keep the name exactly as the owner said it. Never for anonymous sales."""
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
    if not confirmed("customer", name, config):
        return needs_yes("customer", name, f"{name} नए ग्राहक हैं। उन्हें जोड़ दूँ?")
    return as_json(records.add_customer(name))


@tool
def add_item(name: str, name_en: str, unit: str, price: float, config: RunnableConfig) -> str:
    """Add an item that is not in Known items. The first call asks the owner to confirm; call it again after yes.
    name in Devanagari for the name the owner gave (if they correct it, use the corrected name everywhere),
    name_en the same name in English, unit like पैकेट/किलो/लीटर/पीस/बोतल,
    price: selling price per unit in rupees as the owner said it (ask if not said; never 0)."""
    with records.Session() as session:
        existing = records.find_item(session, name) or records.find_item(session, name_en)
        if existing is not None:
            return as_json({"status": "invalid_tool_call", "reason": "item_already_exists",
                            "next": f"Item {existing.name} already exists. For supplier stock call record_delivery with its name and quantity; never add_item again. Sales belong to sales specialist."})
    try:
        transactions.paise(price, positive=True)
    except ValueError:
        return as_json(transactions.rejected("missing_price", f"{name} किस दाम पर बेचना है, और पीस, पैकेट या किलो के हिसाब से?"))
    if not all(value.strip() for value in (name, name_en, unit)):
        return as_json(transactions.rejected("invalid_item", f"{name} का पूरा नाम और इकाई बताइए।"))
    if not confirmed("item", name, config):
        return needs_yes("item", name, f"{name} नया सामान है, {price:g} रुपये प्रति {unit}। इसे जोड़ दूँ?")
    return as_json(records.add_item(name, name_en, unit, price))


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
