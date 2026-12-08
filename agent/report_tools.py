"""Small query tools and one explicit expense write."""

import json
from typing import Literal

from langchain_core.tools import tool
from langchain_core.runnables import RunnableConfig
from agent.tools import propose

from store import queries


@tool
def sales_report(start_date: str, end_date: str) -> str:
    """Sales totals, cash/UPI received from sales and new udhaar for an inclusive YYYY-MM-DD range in shop time.
    Excludes old-debt repayments and expenses. Never call this profit or the cash drawer balance."""
    return json.dumps(queries.sales_report(start_date, end_date), ensure_ascii=False)


@tool
def customer_statement(customer: str) -> str:
    """Current customer's balance and latest 20 udhaar/repayment entries, including their dates."""
    return json.dumps(queries.customer_statement(customer), ensure_ascii=False)


@tool
def record_expense(description: str, amount: float, config: RunnableConfig, payment_mode: Literal["cash", "upi"] = "cash") -> str:
    """Save a clearly stated shop expense such as delivery charges, electricity or rent.
    Never use for a customer payment, supplier stock delivery or an amount whose purpose is unclear."""
    return propose("expense", {"description": description, "amount": amount, "payment_mode": payment_mode}, config)


@tool
def expense_report(start_date: str, end_date: str) -> str:
    """Total recorded expenses for an inclusive YYYY-MM-DD range in shop time."""
    return json.dumps(queries.expense_report(start_date, end_date), ensure_ascii=False)
