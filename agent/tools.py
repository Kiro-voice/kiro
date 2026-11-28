"""The agent's tools. Placeholders for now: they only say "done", nothing is saved yet (no database)."""

from langchain_core.tools import tool


@tool
def stock_in(item: str, quantity: str) -> str:
    """Record new stock that came into the shop."""
    return f"placeholder: stock in recorded ({quantity} {item})"


@tool
def record_sale(item: str, quantity: str) -> str:
    """Record a sale to a customer."""
    return f"placeholder: sale recorded ({quantity} {item})"


@tool
def add_udhaar(customer: str, amount: str) -> str:
    """Record udhaar (credit) given to a customer."""
    return f"placeholder: udhaar recorded ({customer}, {amount})"


@tool
def ask_query(question: str) -> str:
    """Answer a question about the shop's records: stock, sales or udhaar."""
    return "placeholder: no records yet"


@tool
def day_summary() -> str:
    """Summarise everything recorded today."""
    return "placeholder: no records yet"


TOOLS = [stock_in, record_sale, add_udhaar, ask_query, day_summary]
