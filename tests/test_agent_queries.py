import importlib
import json
import os
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from store.models import Base, Customer, Expense, Item, Sale
from store.seed import add_demo_data


class QueryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, {'DATABASE_URL': 'sqlite:///:memory:'}):
            cls.queries = importlib.import_module('store.queries')
            cls.records = importlib.import_module('store.records')
            cls.tools = importlib.import_module('agent.tools')

    def setUp(self):
        engine = create_engine('sqlite:///:memory:')
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.session = sessionmaker(engine, expire_on_commit=False)
        with self.session() as session:
            add_demo_data(session)
            session.commit()
        self.enterContext(patch.object(self.queries, 'Session', self.session))
        self.enterContext(patch.object(self.records, 'Session', self.session))

    def test_date_report_uses_shop_midnight_and_separates_udhaar(self):
        start, end = self.queries.date_range('2001-01-01', '2001-01-01')
        self.assertEqual(start, datetime(2000, 12, 31, 18, 30))
        with self.session() as session:
            item = session.scalar(select(Item))
            session.add_all([
                Sale(item=item, quantity=2, price_each=10, payment_mode='cash', udhaar_amount=0, created_at=start),
                Sale(item=item, quantity=3, price_each=10, payment_mode='upi', udhaar_amount=5, created_at=end-timedelta(seconds=1)),
                Sale(item=item, quantity=100, price_each=10, payment_mode='cash', udhaar_amount=0, created_at=end),
            ])
            session.commit()
        report = self.queries.sales_report('2001-01-01', '2001-01-01')
        self.assertEqual((report['sales_total'], report['cash_from_sales'], report['upi_from_sales'], report['new_udhaar']), (50, 20, 25, 5))
        for start_date, end_date in [('bad', '2001-01-01'), ('2001-02-01','2001-01-01'), ('2001-01-01','2005-01-01')]:
            with self.assertRaises(ValueError):
                self.queries.sales_report(start_date, end_date)

    def test_expenses_store_integer_paise_and_reject_bad_amounts(self):
        result = self.queries.record_expense('delivery', 150.25, 'cash')
        self.assertEqual(result['status'], 'saved')
        with self.session() as session:
            self.assertEqual(session.scalar(select(Expense)).amount_paise, 15025)
        for value in (-5, 0, float('nan'), float('inf'), .001):
            self.assertEqual(self.queries.record_expense('bad', value)['status'], 'not_saved')
        with self.session() as session:
            self.assertEqual(session.scalar(select(func.count()).select_from(Expense)), 1)

    def test_statement_resolves_multilingual_customer(self):
        statement = self.queries.customer_statement('শর্মা জি')
        self.assertEqual(statement['balance'], 300)
        self.assertEqual(statement['entries'][0]['kind'], 'paid')
        self.assertEqual(statement['entries'][0]['amount'], 200)

    def test_expense_can_be_corrected_and_removed(self):
        result = self.queries.record_expense('delivery', 150)
        self.assertEqual(self.records.correct_entry(result['entry_id'], 170)['new_amount'], 170)
        with self.session() as session:
            self.assertEqual(session.scalar(select(Expense)).amount_paise, 17000)
        self.assertTrue(self.records.correct_entry(result['entry_id'], 0)['removed'])
        with self.session() as session:
            self.assertEqual(session.scalar(select(func.count()).select_from(Expense)), 0)

    def test_cash_upi_correction_preserves_quantity_and_udhaar(self):
        sale = self.records.record_sale('Maggi', 2, udhaar_amount=20, customer='Sharma')
        corrected = self.records.correct_payment_mode(sale['entry_id'], 'upi')
        self.assertEqual(corrected['paid_amount'], 10)
        self.assertEqual(self.records.check_stock('Maggi')['stock'], 28)
        self.assertEqual(self.records.udhaar_list('Sharma')['owes'], 320)
        with self.session() as session:
            entry = session.get(Sale, int(sale['entry_id'].split('-')[1]))
            self.assertEqual((entry.quantity, entry.udhaar_amount, entry.payment_mode), (2, 20, 'upi'))
        credit = self.records.record_sale('Maggi', 1, payment_mode='udhaar', customer='Sharma')
        self.assertEqual(self.records.correct_payment_mode(credit['entry_id'], 'cash')['status'], 'not_saved')

    def test_invalid_ledger_numbers_do_not_change_stock_or_balances(self):
        before = self.records.check_stock('Maggi')['stock']
        for value in (-1, 0, float('nan'), float('inf')):
            self.assertEqual(self.records.record_sale('Maggi', value)['status'], 'not_saved')
            self.assertEqual(self.records.stock_in('Maggi', value)['status'], 'not_saved')
            self.assertEqual(self.records.udhaar_paid('Sharma', value)['status'], 'not_saved')
        self.assertEqual(self.records.check_stock('Maggi')['stock'], before)
        self.assertEqual(self.records.udhaar_list('Sharma')['owes'], 300)

    def test_invalid_catalog_entries_cannot_introduce_bad_sale_prices(self):
        for price in (-1, 0, float('inf'), float('nan')):
            self.assertEqual(self.records.add_item('नया सामान','New item','पीस',price)['status'],'not_saved')
        self.assertEqual(self.records.add_customer('  ')['status'],'not_saved')
        self.assertEqual(self.records.record_sale('Maggi',1e308)['status'],'not_saved')
        with self.session() as session:
            self.assertEqual(session.scalar(select(func.count()).select_from(Item)),20)

    def test_a_new_customer_is_added_only_on_a_yes_to_that_question(self):
        from store import transactions
        def config(turn, text):
            return {'configurable': {'thread_id': 'owner', 'turn': turn, 'owner_text': text, 'source_text': text}}
        first = json.loads(self.tools.add_customer.invoke({'name': 'Suresh'}, config('one', 'Suresh ka naya khata banao')))
        self.assertEqual(first['question'], 'Suresh नए ग्राहक हैं। उन्हें जोड़ दूँ?')
        transactions.mark_delivered('owner', 'one')
        self.assertIsNone(transactions.respond('owner', 'two', 'set_aside'))  # asked again later
        self.assertEqual(transactions.respond('owner', 'three', 'yes')['status'], 'pending_confirmation')
        transactions.mark_delivered('owner', 'three')
        saved = transactions.respond('owner', 'four', 'yes')
        self.assertEqual(saved['entries'][0], {'status': 'saved', 'type': 'new_customer', 'customer': 'Suresh',
                                               'transaction_id': saved['entries'][0]['transaction_id']})
        with self.session() as session:
            self.assertIsNotNone(session.scalar(select(Customer).where(Customer.name == 'Suresh')))

    def test_a_made_up_tiny_quantity_is_refused_as_a_quantity_not_an_amount(self):
        from store import transactions
        result = transactions.propose('delivery', {'items': [{'item': 'Maggi', 'quantity': 0.000001}]}, 'owner', 'one')
        self.assertEqual(result['question'], 'मात्रा सही और शून्य से ज़्यादा बताइए।')

    def test_large_stock_entry_needs_yes_not_just_a_later_turn(self):
        def config(turn, text):
            return {'configurable': {'thread_id': 'owner', 'turn': turn, 'owner_text': text, 'allow_confirmation': True}}
        first = self.tools.record_delivery.invoke({'items':[{'item':'Maggi','quantity':100}],'more_to_save':False}, config('one','100 Maggi aaye'))
        self.assertIn('pending_confirmation', first)
        from store import transactions
        transactions.mark_delivered('owner', 'one')
        second = self.tools.record_delivery.invoke({'items':[{'item':'Maggi','quantity':100}],'more_to_save':False}, config('two','stock batao'))
        self.assertIn('pending_confirmation', second)
        self.assertEqual(self.records.check_stock('Maggi')['stock'], 30)
        transactions.mark_delivered('owner', 'two')
        third = transactions.respond('owner', 'three', 'yes')
        self.assertEqual(third['status'], 'saved')
        self.assertEqual(self.records.check_stock('Maggi')['stock'], 130)
