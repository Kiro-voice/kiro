"""Connection to the shop's database.

Local SQLite file for now (database_url in config.yaml). For a cloud database later, set DATABASE_URL in .env
(e.g. a Postgres URL); nothing else changes.
"""

import os

from dotenv import load_dotenv
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from store.models import Base, Item
from voice.config import settings

load_dotenv()
URL = os.environ.get("DATABASE_URL") or settings["database_url"]

engine = create_engine(URL, connect_args={"check_same_thread": False} if URL.startswith("sqlite") else {})
Session = sessionmaker(engine, expire_on_commit=False)


def setup():
    """Creates the tables, and fills in the demo data if the shop is empty."""
    Base.metadata.create_all(engine)
    with Session() as session:
        if session.scalar(select(Item).limit(1)) is None:
            from store.seed import add_demo_data
            add_demo_data(session)
            session.commit()


setup()
