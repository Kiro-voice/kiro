import importlib
import os
import unittest
from unittest.mock import patch

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from store.models import Base, Customer, Item, Sale, UdhaarEntry
from store.seed import add_demo_data


class MultilingualRecordsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Import-time database setup must never touch the shop's real records.
        with patch.dict(os.environ, {"DATABASE_URL": "sqlite:///:memory:"}):
            cls.records = importlib.import_module("store.records")

    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        self.addCleanup(self.engine.dispose)
        Base.metadata.create_all(self.engine)
        self.session = sessionmaker(self.engine, expire_on_commit=False)
        with self.session() as session:
            add_demo_data(session)
            session.commit()
        patcher = patch.object(self.records, "Session", self.session)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_mixed_script_credit_sale_and_correction(self):
        result = self.records.record_sale("ಮ್ಯಾಗಿ", 2, payment_mode="udhaar", customer="Sharma ji")
        self.assertEqual(result["status"], "saved")
        self.assertEqual(result["item"], "मैगी")
        self.assertEqual(result["customer"], "शर्मा जी")
        self.assertEqual(result["total"], 30)
        corrected = self.records.correct_entry(result["entry_id"], 1)
        self.assertEqual(corrected["status"], "saved")
        with self.session() as session:
            sale = session.get(Sale, int(result["entry_id"].split("-")[1]))
            self.assertEqual(sale.quantity, 1)
            self.assertEqual(sale.item.stock, 29)
            self.assertEqual(sale.udhaar_amount, 15)
            self.assertEqual(sale.customer.udhaar_balance, 315)
            entry = session.scalar(select(UdhaarEntry).where(UdhaarEntry.sale_id == sale.id))
            self.assertEqual(entry.amount, 15)

    def test_bengali_repayment_updates_only_intended_customer(self):
        result = self.records.udhaar_paid("শর্মা জি", 70)
        self.assertEqual(result["status"], "saved")
        self.assertEqual(result["customer_owes_now"], 230)
        self.assertEqual(self.records.udhaar_list("ವರ್ಮಾ")["customer"], "वर्मा जी")

    def test_tamil_stock_uses_existing_item(self):
        result = self.records.stock_in("சர்க்கரை", 2)
        self.assertEqual(result["status"], "saved")
        self.assertEqual(result["item"], "चीनी")
        with self.session() as session:
            self.assertEqual(len(session.scalars(select(Item)).all()), 20)

    def test_unknown_customer_does_not_write_credit(self):
        result = self.records.record_sale("Maggi", 1, payment_mode="udhaar", customer="Suresh")
        self.assertEqual(result["status"], "not_saved")
        with self.session() as session:
            self.assertEqual(len(session.scalars(select(Sale)).all()), 3)
            self.assertEqual(len(session.scalars(select(Customer)).all()), 5)


if __name__ == "__main__":
    unittest.main()
