"""Connection to the shop's database.

Local SQLite file for now (database_url in config.yaml). For a cloud database later, set DATABASE_URL in .env
(e.g. a Postgres URL); nothing else changes.
"""

import os

from dotenv import load_dotenv
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.orm import sessionmaker

from store.models import Base, Item
from voice.config import settings

load_dotenv()
URL = os.environ.get("DATABASE_URL") or settings["database_url"]

engine = create_engine(URL, connect_args={"check_same_thread": False} if URL.startswith("sqlite") else {})
Session = sessionmaker(engine, expire_on_commit=False)


def migrate_sales(connection):
    """Add payment allocations without changing any existing ledger values."""
    columns = {column["name"] for column in inspect(connection).get_columns("sales")}
    for name, definition in {"discount_paise": "INTEGER NOT NULL DEFAULT 0",
                             "cash_paise": "INTEGER", "upi_paise": "INTEGER", "gross_paise": "INTEGER"}.items():
        if name not in columns:
            connection.execute(text(f"ALTER TABLE sales ADD COLUMN {name} {definition}"))


def migrate_drafts(connection):
    """Older drafts need a fresh full readback before they can be confirmed."""
    columns = {column["name"] for column in inspect(connection).get_columns("ledger_drafts")}
    if "expanded" not in columns:
        connection.execute(text("ALTER TABLE ledger_drafts ADD COLUMN expanded BOOLEAN NOT NULL DEFAULT FALSE"))


def setup():
    """Creates the tables, and fills in the demo data if the shop is empty."""
    Base.metadata.create_all(engine)
    with engine.begin() as connection:
        migrate_sales(connection)
        migrate_drafts(connection)
    with Session() as session:
        if session.scalar(select(Item).limit(1)) is None:
            from store.seed import add_demo_data
            add_demo_data(session)
            session.commit()


setup()
