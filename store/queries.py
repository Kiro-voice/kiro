"""Dated summaries, customer statements and expenses, all calculated from SQLite."""

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal

from sqlalchemy import func, select

from store.database import Session
from store.models import Expense, Sale, UdhaarEntry
from store.records import SHOP_TIME, num
from store.customers import resolve_customer


def date_range(start_date: str, end_date: str):
    start, end = date.fromisoformat(start_date), date.fromisoformat(end_date)
    if start > end or (end - start).days > 366:
        raise ValueError("Choose an ordered date range of at most one year")
    return tuple(datetime.combine(day, time.min, tzinfo=SHOP_TIME).astimezone(timezone.utc).replace(tzinfo=None)
                 for day in (start, end + timedelta(days=1)))


def sales_report(start_date: str, end_date: str) -> dict:
    start, end = date_range(start_date, end_date)
    with Session() as session:
        where = (Sale.created_at >= start, Sale.created_at < end)
        sales = session.scalars(select(Sale).where(*where)).all()
        return {"status": "ok", "start_date": start_date, "end_date": end_date, "sale_lines": len(sales),
                "sales_total": num(sum(s.total for s in sales)), "new_udhaar": num(sum(s.udhaar_amount for s in sales)),
                "cash_from_sales": num(sum(s.paid_by("cash") for s in sales)),
                "upi_from_sales": num(sum(s.paid_by("upi") for s in sales)),
                "note": "Sale receipts only; excludes old-debt repayments, expenses and opening cash."}


def customer_statement(customer: str) -> dict:
    with Session() as session:
        found, error = resolve_customer(session, customer)
        if error:
            return error | ({"question": f"{customer} नाम का कोई ग्राहक नहीं मिला।"} if error["reason"] == "unknown_customer" else {})
        entries = session.scalars(select(UdhaarEntry).where(UdhaarEntry.customer_id == found.id)
                                  .order_by(UdhaarEntry.created_at.desc(), UdhaarEntry.id.desc()).limit(20)).all()
        return {"status": "ok", "customer": found.name, "balance": num(found.udhaar_balance),
                "entries": [{"entry_id": f"udhaar-{entry.id}", "kind": entry.kind, "amount": num(entry.amount),
                             "at": entry.created_at.replace(tzinfo=timezone.utc).astimezone(SHOP_TIME).isoformat()}
                            for entry in entries], "note": "Latest 20 udhaar entries; balance includes all entries."}


def record_expense(description: str, amount: float, payment_mode: str = "cash") -> dict:
    value = Decimal(str(amount)) * 100
    if not value.is_finite() or value <= 0 or value != value.to_integral_value():
        return {"status": "not_saved", "reason": "Expense must be positive, with at most two decimal places"}
    if payment_mode not in ("cash", "upi") or not description.strip() or len(description) > 200:
        return {"status": "not_saved", "reason": "Provide an expense description and cash or upi payment mode"}
    with Session() as session:
        expense = Expense(description=description.strip(), amount_paise=int(value), payment_mode=payment_mode)
        session.add(expense)
        session.commit()
        return {"status": "saved", "type": "expense", "entry_id": f"expense-{expense.id}",
                "description": expense.description, "amount": num(expense.amount_paise / 100), "payment_mode": payment_mode}


def expense_report(start_date: str, end_date: str) -> dict:
    start, end = date_range(start_date, end_date)
    with Session() as session:
        where = (Expense.created_at >= start, Expense.created_at < end)
        count, paise = session.execute(select(func.count(Expense.id), func.coalesce(func.sum(Expense.amount_paise), 0))
                                      .where(*where)).one()
        return {"status": "ok", "start_date": start_date, "end_date": end_date,
                "entries": count, "total": num(paise / 100)}
