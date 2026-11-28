"""The agent's tools: each one saves to or reads from the shop's database (store/records.py) and returns JSON.

Names: use the shop's item and customer names from the prompt. Tools match small spelling differences on their own.

New customers and items need the shopkeeper's yes: add_customer / add_item only work for a name kiro asked about
in an earlier turn of the conversation, never in the same turn the name first came up.
more_to_save on the save tools tells the agent whether to keep going after a save (several items in one
message) or to finish with a read-back made from the saved results.
Double checks work the same way: a big sale total or a large quantity is saved only when the same entry is sent
again in a later turn, after kiro has read it back.
"""

import json
from typing import Literal

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from store import records
from store.names import SAME_ABOVE, similarity

# Names kiro has to ask about, per conversation: {conversation: {("customer" | "item", name): turn}}
asked_about: dict[str, dict[tuple[str, str], str]] = {}


def as_json(result: dict) -> str:
    return json.dumps(result, ensure_ascii=False)


def ids(config: RunnableConfig) -> tuple[str, str]:
    settings = config.get("configurable", {})
    return settings.get("thread_id", ""), settings.get("turn", "")


def note_unknown(result: dict, config: RunnableConfig) -> dict:
    """Remembers names a save couldn't find, so a later add_customer / add_item for them is allowed."""
    if result.get("reason") in ("unknown_customer", "unknown_item"):
        conversation, turn = ids(config)
        kind = "customer" if result["reason"] == "unknown_customer" else "item"
        asked_about.setdefault(conversation, {})[(kind, result["name"])] = turn
    return result


def confirmed(kind: str, name: str, config: RunnableConfig) -> bool:
    """True if kiro asked about this name in an earlier turn (so the shopkeeper has answered since)."""
    conversation, turn = ids(config)
    asked = asked_about.setdefault(conversation, {})
    for (asked_kind, asked_name), asked_turn in asked.items():
        if asked_kind == kind and asked_turn != turn and similarity(name, asked_name) >= SAME_ABOVE:
            return True
    asked[(kind, name)] = turn  # now it has been asked about; a yes in his next turn makes it count
    return False


# Entries read back for a double check (big sale total, large quantity), per conversation:
# {conversation: [(tool, item as said, item as saved, quantity, price_each, turn)]}
double_checks: dict[str, list[tuple]] = {}


def double_checked(tool: str, item: str, quantity: float, price_each: float | None, config: RunnableConfig) -> bool:
    """True if this same entry was read back for a double check in an earlier turn (so the shopkeeper has answered)."""
    conversation, turn = ids(config)
    return any(t == tool and q == quantity and p == price_each and asked_turn != turn
               and max(similarity(item, said), similarity(item, saved)) >= SAME_ABOVE
               for t, said, saved, q, p, asked_turn in double_checks.get(conversation, []))


def note_double_check(tool: str, item: str, quantity: float, price_each: float | None, result: dict,
                      config: RunnableConfig) -> dict:
    if result.get("reason") == "needs_double_check":
        conversation, turn = ids(config)
        double_checks.setdefault(conversation, []).append((tool, item, result["item"], quantity, price_each, turn))
    return result


def needs_yes(kind: str, name: str) -> str:
    return as_json({"status": "not_saved", "reason": "needs_confirmation", "name": name,
                    "next": f"Ask the shopkeeper to confirm {name} is a new {kind}. Only after he says yes "
                            f"(in his next message) call add_{kind} again."})


@tool
def stock_in(item: str, quantity: float, more_to_save: bool, config: RunnableConfig) -> str:
    """Record new stock that came into the shop (a supplier delivery), e.g. "20 packet Parle-G aaye".
    Several items in one message: one call per item.
    more_to_save: true if this message still has something else to save after this call, else false."""
    checked = double_checked("stock_in", item, quantity, None, config)
    result = records.stock_in(item, quantity, checked)
    return as_json(note_double_check("stock_in", item, quantity, None, note_unknown(result, config), config))


@tool
def record_sale(item: str, quantity: float, more_to_save: bool, config: RunnableConfig,
                payment_mode: Literal["cash", "upi", "udhaar"] = "cash", udhaar_amount: float | None = None,
                price_each: float | None = None, customer: str | None = None) -> str:
    """Record a sale, including things given on udhaar. Several items in one message: one call per item. Examples:
    "गुप्ता जी को 3 पैकेट मैगी उधार दिए" -> item मैगी, quantity 3, payment_mode udhaar, customer गुप्ता जी.
    "शर्मा जी को 2 अमूल बटर दिए, 100 उधार" -> item अमूल बटर, quantity 2, udhaar_amount 100, customer शर्मा जी.
    customer whenever a name is said for the sale.
    payment_mode is cash unless the shopkeeper says UPI (online, PhonePe, GPay, Paytm) or udhaar (on credit).
    Whole sale on udhaar: payment_mode udhaar. Only part of it on udhaar ("100 udhaar, baaki cash"): udhaar_amount
    in rupees, and payment_mode for the rest (cash unless he says UPI). Udhaar needs the customer's name.
    The udhaar goes into the customer's account automatically: never also call add_udhaar for a sale.
    price_each only if he says a price different from the usual one.
    more_to_save: true if this message still has something else to save after this call, else false."""
    checked = double_checked("record_sale", item, quantity, price_each, config)
    result = records.record_sale(item, quantity, payment_mode, udhaar_amount, price_each, customer, checked)
    return as_json(note_double_check("record_sale", item, quantity, price_each, note_unknown(result, config), config))


@tool
def add_udhaar(customer: str, amount: float, more_to_save: bool, config: RunnableConfig) -> str:
    """Record NEW udhaar (credit) GIVEN to a customer as money, in rupees, when he names no item:
    "शर्मा जी ने 500 रुपये उधार लिए". If he names an item ("3 पैकेट मैगी उधार दिए"), it is a sale: use record_sale,
    never this. Never for money paid back. amount must be a rupee amount he said; never guess it.
    A customer name is required.
    more_to_save: true if this message still has something else to save after this call, else false."""
    return as_json(note_unknown(records.add_udhaar(customer, amount), config))


@tool
def udhaar_paid(customer: str, amount: float, more_to_save: bool, config: RunnableConfig) -> str:
    """Record a customer PAYING BACK udhaar, in rupees: "wapas de diye", "lauta diye", "jama kar diye", "chuka diye".
    more_to_save: true if this message still has something else to save after this call, else false."""
    return as_json(note_unknown(records.udhaar_paid(customer, amount), config))


@tool
def add_customer(name: str, config: RunnableConfig) -> str:
    """Create a new customer, only after the shopkeeper has said yes to it being a new person."""
    if not confirmed("customer", name, config):
        return needs_yes("customer", name)
    return as_json(records.add_customer(name))


@tool
def add_item(name: str, name_en: str, unit: str, price: float, config: RunnableConfig) -> str:
    """Create a new item, only after the shopkeeper has said yes to it being new and told its selling price.
    name in Devanagari as spoken, name_en in English, unit like पैकेट/किलो/लीटर/पीस/बोतल, price per unit in rupees."""
    if not confirmed("item", name, config):
        return needs_yes("item", name)
    return as_json(records.add_item(name, name_en, unit, price))


@tool
def update_price(item: str, new_price: float, more_to_save: bool) -> str:
    """Change an item's selling price per unit, in rupees, e.g. "Maggi ka daam 16 rupaye kar do".
    more_to_save: true if this message still has something else to save after this call, else false."""
    return as_json(records.update_price(item, new_price))


@tool
def correct_entry(entry_id: str, new_value: float, more_to_save: bool) -> str:
    """Fix a mistake in an entry saved earlier. entry_id comes from that earlier tool result (like sale-12,
    stock-5, udhaar-3); never ask the shopkeeper for it. new_value is the right quantity (sale, stock) or amount in
    rupees (udhaar); 0 removes the entry.
    more_to_save: true if this message still has something else to save after this call, else false."""
    return as_json(records.correct_entry(entry_id, new_value))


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


TOOLS = [stock_in, record_sale, add_udhaar, udhaar_paid, add_customer, add_item, update_price, correct_entry,
         check_stock, restock_list, udhaar_list, today_sales, today_summary]
