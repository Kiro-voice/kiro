"""The shop's records: items, customers, stock coming in, sales, and udhaar.

Names are stored the way speech-to-text writes them (Devanagari), so what the shopkeeper says matches.
Times are stored in UTC.
"""

from datetime import datetime, timezone

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class Item(Base):
    __tablename__ = "items"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)  # as spoken, e.g. पारले-जी
    name_en: Mapped[str] = mapped_column(String(64))            # for the page, e.g. Parle-G
    unit: Mapped[str] = mapped_column(String(16))               # पैकेट, किलो, लीटर, पीस, बोतल
    price: Mapped[float]                                        # selling price per unit, in rupees
    stock: Mapped[float]                                        # can go below 0 if a sale was bigger than the count
    low_stock_limit: Mapped[float] = mapped_column(default=5)   # below this, kiro flags it for the next order
    large_quantity_limit: Mapped[float] = mapped_column(default=50)  # above this, a sale or stock-in is double-checked
    created_at: Mapped[datetime] = mapped_column(default=now)


class Customer(Base):
    __tablename__ = "customers"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)  # one name per person, e.g. शर्मा जी
    udhaar_balance: Mapped[float] = mapped_column(default=0)    # udhaar left in their account right now
    created_at: Mapped[datetime] = mapped_column(default=now)


class StockEntry(Base):
    """Stock that came into the shop."""
    __tablename__ = "stock_entries"
    __table_args__ = {"sqlite_autoincrement": True}  # a removed entry's id is never given to a new one
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"))
    quantity: Mapped[float]
    created_at: Mapped[datetime] = mapped_column(default=now)
    item: Mapped[Item] = relationship()


class Sale(Base):
    __tablename__ = "sales"
    __table_args__ = {"sqlite_autoincrement": True}  # a removed entry's id is never given to a new one
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"))
    quantity: Mapped[float]
    price_each: Mapped[float]
    # How the part not on udhaar was paid (cash or upi); "udhaar" when the whole sale is on udhaar
    payment_mode: Mapped[str] = mapped_column(String(8), default="cash")
    udhaar_amount: Mapped[float] = mapped_column(default=0)     # how much of this sale went on udhaar, in rupees
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id"))  # empty if no name was given
    customer_name: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(default=now)
    item: Mapped[Item] = relationship()
    customer: Mapped[Customer | None] = relationship()

    @property
    def total(self) -> float:
        return self.quantity * self.price_each


class UdhaarEntry(Base):
    """Credit given to a customer, or paid back. A customer's balance = given - paid."""
    __tablename__ = "udhaar_entries"
    __table_args__ = {"sqlite_autoincrement": True}  # a removed entry's id is never given to a new one
    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    customer_name: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(8))  # "given" or "paid"
    amount: Mapped[float]                         # always positive
    balance_after: Mapped[float] = mapped_column(default=0)  # udhaar left in their account after this entry
    sale_id: Mapped[int | None] = mapped_column(ForeignKey("sales.id"))  # set when the udhaar came from a sale
    created_at: Mapped[datetime] = mapped_column(default=now)
    customer: Mapped[Customer] = relationship()
    sale: Mapped[Sale | None] = relationship()
