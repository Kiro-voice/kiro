"""Real SQLite integration tests; no speech, API calls or real shop database."""
import importlib
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest.mock import patch

from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import sessionmaker

from store.models import Base, Customer, Expense, Item, LedgerDraft, Sale, StockCount, StockEntry, UdhaarEntry, now
from store.seed import add_demo_data


class TransactionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, {"DATABASE_URL": "sqlite:///:memory:"}):
            cls.tx = importlib.import_module('store.transactions')
            cls.queries = importlib.import_module('store.queries')
            cls.db = importlib.import_module('store.database')

    def setUp(self):
        self.directory = self.enterContext(tempfile.TemporaryDirectory())
        self.engine = create_engine(f'sqlite:///{self.directory}/test.db', connect_args={'check_same_thread': False})
        self.addCleanup(self.engine.dispose)
        Base.metadata.create_all(self.engine)
        self.session = sessionmaker(self.engine, expire_on_commit=False)
        with self.session() as session:
            add_demo_data(session)
            session.commit()
        self.enterContext(patch.object(self.tx.records, 'Session', self.session))
        self.enterContext(patch.object(self.queries, 'Session', self.session))
        self.initial_sales = self.count(Sale)
        self.initial_stock = self.stock()
        self.turn = 0

    def count(self, model):
        with self.session() as session:
            return session.scalar(select(func.count()).select_from(model))

    def stock(self, item='Maggi'):
        return self.tx.records.check_stock(item)['stock']

    def propose(self, kind='bill', args=None, *, conversation='owner', turn=None):
        self.turn += 1
        return self.tx.propose(kind, args if args is not None else {'items': [{'item': 'Maggi', 'quantity': 2}]}, conversation, turn or str(self.turn))

    def confirm(self, turn=None, *, conversation='owner', response='yes'):
        with self.session() as session:
            rows = session.scalars(select(LedgerDraft).where(LedgerDraft.conversation == conversation, LedgerDraft.status == 'pending')).all()
            turns = [row.readback_turn for row in rows]
        for readback_turn in turns:
            self.tx.mark_delivered(conversation, readback_turn)
        self.turn += 1
        return self.tx.respond(conversation, turn or str(self.turn), response)

    def owner_turns(self, *steps):
        """Each step is (turn, what the owner says, or a (kind, args) proposal kiro reads back that turn)."""
        result = None
        for turn, step in steps:
            if isinstance(step, tuple):
                self.tx.respond('owner', turn, 'set_aside')  # an ordinary message, not a yes
                result = self.tx.propose(step[0], step[1], 'owner', turn)
            else:
                result = self.tx.respond('owner', turn, step)
            self.tx.mark_delivered('owner', turn)
        return result

    def test_yes_saves_only_the_entry_just_read_then_asks_about_the_older_one(self):
        result = self.owner_turns(('1', ('credit', {'customer': 'Sharma', 'amount': 2500})),
                                  ('2', ('delivery', {'items': [{'item': 'Maggi', 'quantity': 60}]})), ('3', 'yes'))
        self.assertEqual([entry['type'] for entry in result['entries']], ['delivery'])
        self.assertIn('शर्मा जी', result['next'])
        self.assertEqual(self.tx.records.udhaar_list('Sharma')['owes'], 300)
        self.owner_turns(('4', 'yes'))
        self.assertEqual(self.tx.records.udhaar_list('Sharma')['owes'], 2800)

    def test_no_cancels_only_the_entry_just_read(self):
        result = self.owner_turns(('1', ('credit', {'customer': 'Sharma', 'amount': 2500})),
                                  ('2', ('delivery', {'items': [{'item': 'Maggi', 'quantity': 60}]})), ('3', 'no'))
        self.assertIn('शर्मा जी', result['question'])
        self.owner_turns(('4', 'yes'))
        self.assertEqual(self.tx.records.udhaar_list('Sharma')['owes'], 2800)
        self.assertEqual(self.stock(), self.initial_stock)

    def test_new_udhaar_customer_is_one_question_and_one_yes_adds_them_and_saves(self):
        result = self.owner_turns(('1', ('bill', {'items': [{'item': 'Bisleri', 'quantity': 2}], 'udhaar': 'rest', 'customer': 'राकेश जी'})))
        self.assertEqual(result['question'], 'राकेश जी नए ग्राहक हैं। उन्हें जोड़कर 2 बोतल बिसलेरी के 40 रुपये उधार लिख दूँ?')
        self.assertEqual(self.count(Customer), 5)
        saved = self.owner_turns(('2', 'yes'))
        self.assertEqual(saved['status'], 'saved')
        self.assertEqual(self.tx.records.udhaar_list('राकेश जी')['owes'], 40)

    def test_simple_multi_item_cash_bill_is_one_atomic_operation_and_undo_restores_it(self):
        result = self.propose(args={'items': [{'item': 'Maggi', 'quantity': 2}, {'item': 'Amul Butter', 'quantity': 1}]})
        self.assertEqual(result['status'], 'saved')
        self.assertEqual(self.count(Sale), self.initial_sales + 2)
        self.assertEqual(self.stock(), self.initial_stock - 2)
        undone = self.tx.undo('owner')
        self.assertEqual(undone['status'], 'undone')
        self.assertEqual(self.stock(), self.initial_stock)
        self.assertEqual(self.count(Sale), self.initial_sales)
        self.assertEqual(self.tx.undo('owner')['transaction_id'], undone['transaction_id'])
        with self.session() as session:
            self.assertEqual(session.get(LedgerDraft, result['transaction_id']).status, 'undone')

    def test_missing_150_is_never_guessed_or_written(self):
        result = self.propose(args={'items': [{'item': 'Maggi', 'quantity': 1, 'price_each': 350}], 'bill_total': 350, 'upi': 200})
        self.assertEqual(result['reason'], 'payment_mismatch')
        self.assertEqual(result['missing_amount'], 150)
        self.assertEqual(self.count(Sale), self.initial_sales)
        self.assertEqual(self.count(LedgerDraft), 0)
        self.assertEqual(self.stock(), self.initial_stock)

    def test_declared_total_and_tendered_cash_do_not_silently_change_a_bill(self):
        for extra in ({'bill_total': 500}, {'cash': 500}):
            self.assertEqual(self.propose(args={'items': [{'item': 'Maggi', 'quantity': 2}], **extra})['status'], 'not_saved')
        self.assertEqual(self.count(Sale), self.initial_sales)

    def test_whole_bill_on_udhaar_without_a_stated_amount_uses_the_bill_total(self):
        result = self.propose(args={'items': [{'item': 'Maggi', 'quantity': 2}], 'udhaar': 'rest', 'customer': 'Sharma'})
        self.assertEqual(result['status'], 'saved')
        self.assertEqual(self.tx.records.udhaar_list('Sharma')['owes'], 300 + 2 * self.tx.records.check_stock('Maggi')['price'])

    def test_split_discount_and_credit_commit_only_after_confirmation_and_reports_balance(self):
        before = self.tx.records.today_summary()['sales_by_payment_mode']
        result = self.propose(args={'items': [{'item': 'Maggi', 'quantity': 2}, {'item': 'Amul Butter', 'quantity': 1}],
                                    'cash': 20, 'upi': 30, 'udhaar': 30, 'discount': 10, 'bill_total': 80, 'customer': 'Sharma'})
        self.assertEqual(result['status'], 'pending_confirmation')
        self.assertEqual(self.count(Sale), self.initial_sales)
        saved = self.confirm()
        self.assertEqual(saved['status'], 'saved')
        self.assertEqual(self.tx.records.udhaar_list('Sharma')['owes'], 330)
        with self.session() as session:
            sales = session.scalars(select(Sale).where(Sale.id > 3)).all()
            self.assertEqual(sum(s.total for s in sales), 80)
            self.assertEqual(sum(s.cash_paise for s in sales), 2000)
            self.assertEqual(sum(s.upi_paise for s in sales), 3000)
            self.assertEqual(sum(s.discount_paise for s in sales), 1000)
        after = self.tx.records.today_summary()['sales_by_payment_mode']
        self.assertEqual({key: after[key] - before[key] for key in after}, {'cash': 20, 'upi': 30, 'udhaar': 30})
        day = now().replace(tzinfo=__import__('datetime').timezone.utc).astimezone(self.tx.records.SHOP_TIME).date().isoformat()
        report = self.queries.sales_report(day, day)
        dashboard = self.tx.records.dashboard()['today']
        self.assertEqual(report['cash_from_sales'], dashboard['cash'])
        self.assertEqual(report['upi_from_sales'], dashboard['upi'])
        self.assertEqual(report['sales_total'], dashboard['sales_total'])

    def test_unheard_or_same_turn_yes_repeats_instead_of_committing(self):
        result = self.propose('credit', {'customer': 'Sharma', 'amount': 2500}, turn='first')
        self.assertEqual(self.tx.respond('owner', 'second', 'yes')['status'], 'pending_confirmation')
        self.tx.mark_delivered('owner', 'second')
        self.assertEqual(self.tx.respond('owner', 'second', 'yes')['status'], 'pending_confirmation')
        self.assertEqual(self.tx.records.udhaar_list('Sharma')['owes'], 300)
        self.assertEqual(result['status'], 'pending_confirmation')

    def test_repayment_and_overpayment(self):
        result = self.propose('repayment', {'customer': 'Sharma', 'amount': 301})
        self.assertEqual(result['reason'], 'overpayment')
        self.assertEqual(self.propose('repayment', {'customer': 'Sharma', 'amount': 100})['status'], 'saved')
        self.assertEqual(self.tx.records.udhaar_list('Sharma')['owes'], 200)

    def test_customer_disambiguation_is_shared_with_read_tools(self):
        with self.session() as session:
            session.add_all([Customer(name='Ramesh Kumar', udhaar_balance=450), Customer(name='Ramesh Yadav', udhaar_balance=0)])
            session.commit()
        result = self.propose('credit', {'customer': 'Ramesh', 'amount': 100})
        self.assertEqual(result['reason'], 'ambiguous_customer')
        self.assertEqual([c['balance'] for c in result['candidates']], [450, 0])
        self.assertEqual(self.tx.records.udhaar_list('Ramesh')['reason'], 'ambiguous_customer')
        self.assertEqual(self.queries.customer_statement('Ramesh')['reason'], 'ambiguous_customer')
        self.assertEqual(self.propose('credit', {'customer': 'Ramesh Kumar', 'amount': 100})['status'], 'saved')

    def test_loose_items_by_rupee_value_or_in_grams_and_millilitres(self):
        def line(items):
            result = self.propose(args={'items': items})
            entry = result['entries'][0]
            return entry['quantity'], entry['total']
        self.assertEqual(line([{'item': 'Rice', 'rupees': 30}]), (0.5, 30))  # ₹60 a kilo
        self.assertEqual(line([{'item': 'Rice', 'rupees': 50}]), (0.833, 50))  # the line costs what was said
        self.assertEqual(line([{'item': 'Sugar', 'quantity': 250, 'unit': 'ग्राम'}]), (0.25, 11.25))
        self.assertEqual(line([{'item': 'Sugar', 'quantity': 125, 'unit': 'g'}]), (0.125, 5.63))  # 5.625, rounded up
        self.assertEqual(line([{'item': 'Mustard Oil', 'quantity': 500, 'unit': 'ml'}]), (0.5, 85))
        self.assertEqual(line([{'item': 'Maggi', 'rupees': 30}]), (2, 30))
        with self.session() as session:
            payload, *_ = self.tx.prepare(session, 'bill', {'items': [{'item': 'Rice', 'rupees': 30}]})
        self.assertTrue(self.tx.describe('bill', payload).startswith('500 ग्राम चावल 30 रुपये'))

    def test_a_value_or_unit_that_does_not_fit_the_item_is_asked_not_guessed(self):
        sales = self.count(Sale)
        uneven = self.propose(args={'items': [{'item': 'Maggi', 'rupees': 20}]})
        self.assertEqual(uneven['question'], '20 रुपये में 1.333 पैकेट मैगी बनते हैं। कितने पैकेट बिके?')
        grams_of_packets = self.propose(args={'items': [{'item': 'Maggi', 'quantity': 250, 'unit': 'ग्राम'}]})
        self.assertEqual(grams_of_packets['reason'], 'unit_mismatch')
        packets_of_loose = self.propose(args={'items': [{'item': 'Rice', 'quantity': 2, 'unit': 'पैकेट'}]})
        self.assertIn('चावल किलो के हिसाब से है', packets_of_loose['question'])
        self.assertEqual(self.count(Sale), sales)

    def test_loose_sale_keeps_exact_money_in_persisted_totals(self):
        result = self.propose(args={'items': [{'item': 'Rice', 'rupees': 50}]})
        entry_id = int(result['entries'][0]['entry_id'].split('-')[1])
        with self.session() as session:
            sale = session.get(Sale, entry_id)
            self.assertEqual(sale.quantity, 0.833)
            self.assertEqual(sale.price_each, 60)
            self.assertEqual(sale.total, 50)
            self.assertEqual(sale.paid_by('cash'), 50)
            self.assertEqual(session.scalar(select(Sale.total).where(Sale.id == entry_id)), 50)
        rounded = self.propose(args={'items': [{'item': 'Sugar', 'quantity': 125, 'unit': 'g'}]})
        with self.session() as session:
            sale = session.get(Sale, int(rounded['entries'][0]['entry_id'].split('-')[1]))
            self.assertEqual(sale.total, 5.63)

    def test_quantities_above_10_need_confirmation(self):
        self.assertEqual(self.propose(args={'items': [{'item': 'Maggi', 'quantity': 10}]})['status'], 'saved')
        self.assertEqual(self.propose(args={'items': [{'item': 'Maggi', 'quantity': 11}]})['status'], 'pending_confirmation')

    def test_a_sale_bigger_than_the_stock_asks_the_count_and_never_goes_below_zero(self):
        with self.session() as session:
            self.tx.records.find_item(session, 'Amul Butter').stock = 1
            session.commit()
        sales = self.count(Sale)
        asked = self.propose(args={'items': [{'item': 'Amul Butter', 'quantity': 2}]})
        self.assertEqual(asked['reason'], 'stock_short')
        self.assertEqual(asked['question'], 'अमूल बटर की बिक्री 2 पैकेट की है, पर स्टॉक में 1 पैकेट ही लिखे हैं। '
                                            'बिक्री से पहले स्टॉक में कितने पैकेट अमूल बटर थे?')
        self.assertEqual(self.count(LedgerDraft), 0)  # nothing waits to be saved with a wrong stock
        too_few = self.propose(args={'items': [{'item': 'Amul Butter', 'quantity': 2, 'stock_before': 1}]})
        self.assertIn('आपने 1 पैकेट बताए', too_few['question'])
        read = self.propose(args={'items': [{'item': 'Amul Butter', 'quantity': 2, 'stock_before': 5}]})
        self.assertEqual(read['status'], 'pending_confirmation')
        self.assertTrue(read['question'].startswith('स्टॉक में अमूल बटर 5 पैकेट थे, रिकॉर्ड में 1 लिखे थे, उसे 5 कर दूँगी। '
                                                    '2 पैकेट अमूल बटर 120 रुपये'))
        saved = self.confirm()
        self.assertEqual([entry['type'] for entry in saved['entries'][0]['entries']], ['stock_count', 'sale'])
        self.assertEqual(self.stock('Amul Butter'), 3)
        self.assertEqual(self.count(Sale), sales + 1)
        with self.session() as session:
            count = session.scalar(select(StockCount))
            self.assertEqual((count.recorded, count.counted), (1, 5))

    def test_high_value_and_any_catalogue_price_override_require_confirmation(self):
        for price in (16, 2001, 70):
            self.assertEqual(self.propose(args={'items': [{'item': 'Maggi', 'quantity': 1, 'price_each': price}]})['status'], 'pending_confirmation')
        self.assertEqual(self.count(Sale), self.initial_sales)

    def test_long_bill_yes_first_repeats_then_confirms(self):
        with self.session() as session:
            names = session.scalars(select(Item.name).limit(6)).all()
        result = self.propose(args={'items': [{'item': name, 'quantity': 1} for name in names]})
        self.assertIn('पूरी सूची', result['question'])
        repeated = self.confirm()
        self.assertEqual(repeated['status'], 'pending_confirmation')
        for name in names:
            self.assertIn(name, repeated['question'])
        self.assertEqual(self.count(Sale), self.initial_sales)
        self.assertEqual(self.confirm()['status'], 'saved')
        self.assertEqual(self.count(Sale), self.initial_sales + 6)

    def test_inventory_bulk_and_long_list_follow_the_same_confirmation_rules(self):
        initial = self.count(StockEntry)
        self.assertEqual(self.propose('delivery', {'items': [{'item': 'Maggi', 'quantity': 11}]})['status'], 'pending_confirmation')
        self.assertEqual(self.count(StockEntry), initial)
        self.assertEqual(self.confirm()['status'], 'saved')
        self.assertEqual(self.stock(), self.initial_stock + 11)
        with self.session() as session:
            names = session.scalars(select(Item.name).limit(6)).all()
        self.propose('delivery', {'items': [{'item': name, 'quantity': 1} for name in names]})
        self.assertEqual(self.confirm()['status'], 'pending_confirmation')
        self.assertEqual(self.confirm()['status'], 'saved')

    def test_retry_after_restart_or_concurrently_cannot_duplicate_a_sale(self):
        arguments = {'items': [{'item': 'Maggi', 'quantity': 2}]}
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.tx.propose('bill', arguments, 'owner', 'same-turn'), range(2)))
        self.assertEqual(results[0]['transaction_id'], results[1]['transaction_id'])
        self.assertEqual(self.count(Sale), self.initial_sales + 1)
        self.assertEqual(self.tx.propose('bill', arguments, 'owner', 'same-turn')['transaction_id'], results[0]['transaction_id'])
        self.assertEqual(self.propose(args=arguments)['status'], 'saved')  # New turn may legitimately repeat a sale.
        self.assertEqual(self.count(Sale), self.initial_sales + 2)

    def test_failure_mid_bill_rolls_back_all_items_and_journal(self):
        original = self.tx.records.stock_alerts
        count = 0
        def fail_on_second(*args):
            nonlocal count
            count += 1
            if count == 2:
                raise RuntimeError('disk failure')
            return original(*args)
        with patch.object(self.tx.records, 'stock_alerts', side_effect=fail_on_second):
            with self.assertRaisesRegex(RuntimeError, 'disk failure'):
                self.propose(args={'items': [{'item': 'Maggi', 'quantity': 2}, {'item': 'Amul Butter', 'quantity': 1}]})
        self.assertEqual(self.count(Sale), self.initial_sales)
        self.assertEqual(self.count(LedgerDraft), 0)
        self.assertEqual(self.stock(), self.initial_stock)

    def test_stale_balance_or_stock_cannot_commit_a_previous_readback(self):
        self.propose('credit', {'customer': 'Sharma', 'amount': 2500})
        self.tx.records.udhaar_paid('Sharma', 50)
        result = self.confirm()
        self.assertEqual(result['reason'], 'stale_draft')
        self.assertEqual(self.tx.records.udhaar_list('Sharma')['owes'], 250)

    def test_wrong_conversation_cannot_confirm_and_new_number_is_not_yes(self):
        self.propose('credit', {'customer': 'Sharma', 'amount': 2500})
        self.assertEqual(self.tx.respond('other', 'two', 'yes')['reason'], 'no_pending_draft')
        self.assertEqual(self.tx.records.udhaar_list('Sharma')['owes'], 300)

    def test_unrelated_turn_invalidates_old_confirmation_delivery(self):
        self.propose('credit', {'customer': 'Sharma', 'amount': 2500})
        self.tx.mark_delivered('owner', '1')
        self.tx.respond('owner', 'two', 'set_aside')
        self.assertEqual(self.tx.respond('owner', 'three', 'yes')['status'], 'pending_confirmation')
        self.assertEqual(self.tx.records.udhaar_list('Sharma')['owes'], 300)

    def test_defer_cancel_expiry_and_revision_leave_no_half_entries(self):
        for phrase, status in [('wait', 'parked'), ('no', 'cancelled')]:
            result = self.propose('credit', {'customer': 'Sharma', 'amount': 2500})
            self.tx.respond('owner', 'next', phrase)
            with self.session() as session:
                self.assertEqual(session.get(LedgerDraft, result['draft_id']).status, status)
        expired = self.propose('credit', {'customer': 'Sharma', 'amount': 2500})
        with self.session() as session:
            session.get(LedgerDraft, expired['draft_id']).expires_at = now() - timedelta(seconds=1)
            session.commit()
        self.assertEqual(self.tx.respond('owner', 'later', 'yes')['reason'], 'no_pending_draft')
        old = self.propose('credit', {'customer': 'Sharma', 'amount': 2500})
        self.tx.mark_delivered('owner', str(self.turn))
        revised = self.propose('credit', {'customer': 'Sharma', 'amount': 2600})
        self.assertEqual(self.tx.respond('owner', 'again', 'yes')['status'], 'pending_confirmation')
        with self.session() as session:
            self.assertEqual(session.get(LedgerDraft, old['draft_id']).status, 'superseded')
        self.assertEqual(self.confirm()['status'], 'saved')
        self.assertEqual(self.tx.records.udhaar_list('Sharma')['owes'], 2900)

    def test_invalid_money_quantity_unknown_item_and_duplicate_lines_save_nothing(self):
        for value in (-1, 0, float('nan'), float('inf'), .001):
            self.assertEqual(self.propose('credit', {'customer': 'Sharma', 'amount': value})['status'], 'not_saved')
        for value in (-1, 0, float('nan'), float('inf')):
            self.assertEqual(self.propose(args={'items': [{'item': 'Maggi', 'quantity': value}]})['status'], 'not_saved')
        for lines in ([{'item': 'unlisted', 'quantity': 1}], [{'item': 'Maggi', 'quantity': 1}] * 2):
            self.assertEqual(self.propose(args={'items': lines})['status'], 'not_saved')
        self.assertEqual(self.count(Sale), self.initial_sales)
        self.assertEqual(self.count(LedgerDraft), 0)

    def test_corrections_and_price_changes_wait_for_confirmation(self):
        result = self.propose()
        sale_id = result['entries'][0]['entry_id']
        self.assertEqual(self.propose('correction', {'entry_id': sale_id, 'new_value': 3})['status'], 'pending_confirmation')
        self.assertEqual(self.stock(), self.initial_stock - 2)
        self.assertEqual(self.confirm()['status'], 'saved')
        self.assertEqual(self.stock(), self.initial_stock - 3)
        with self.session() as session:
            sale = session.get(Sale, int(sale_id.split('-')[1]))
            self.assertEqual(sale.total, 45)
            self.assertEqual(sale.cash_paise, 4500)
        self.propose('price', {'item': 'Maggi', 'new_price': 17})
        self.assertEqual(self.tx.records.check_stock('Maggi')['price'], 15)
        self.confirm()
        self.assertEqual(self.tx.records.check_stock('Maggi')['price'], 17)

    def test_modified_receipt_and_expired_undo_are_rejected(self):
        result = self.propose()
        self.tx.records.correct_entry(result['entries'][0]['entry_id'], 3)
        self.assertEqual(self.tx.undo('owner')['reason'], 'entry_changed')
        with self.session() as session:
            session.get(LedgerDraft, result['transaction_id']).committed_at = now() - timedelta(seconds=121)
            session.commit()
        self.assertEqual(self.tx.undo('owner')['reason'], 'undo_unavailable')

    def test_integer_paise_prevents_float_arithmetic_errors(self):
        result = self.propose(args={'items': [{'item': 'Maggi', 'quantity': 3, 'price_each': .1}], 'upi': .3})
        self.assertEqual(result['status'], 'pending_confirmation')  # Price differs from catalogue.
        self.assertEqual(self.confirm()['status'], 'saved')
        with self.session() as session:
            sale = session.scalar(select(Sale).order_by(Sale.id.desc()))
            self.assertEqual(sale.upi_paise, 30)

    def test_schema_upgrade_preserves_old_sales_and_is_repeatable(self):
        engine = create_engine('sqlite://')
        self.addCleanup(engine.dispose)
        with engine.begin() as connection:
            connection.execute(text('CREATE TABLE sales (id INTEGER PRIMARY KEY, quantity FLOAT, price_each FLOAT)'))
            connection.execute(text('INSERT INTO sales VALUES (1, 2, 15)'))
            self.db.migrate_sales(connection)
            self.db.migrate_sales(connection)
            row = connection.execute(text('SELECT quantity, price_each, discount_paise, cash_paise, upi_paise, gross_paise FROM sales')).one()
            self.assertEqual(tuple(row), (2, 15, 0, None, None, None))

    def test_old_drafts_gain_expanded_without_losing_pending_proposals(self):
        engine = create_engine('sqlite://')
        self.addCleanup(engine.dispose)
        with engine.begin() as connection:
            connection.execute(text('CREATE TABLE ledger_drafts (id TEXT PRIMARY KEY, status TEXT, payload TEXT, delivered BOOLEAN)'))
            connection.execute(text("INSERT INTO ledger_drafts VALUES ('old-draft', 'pending', :payload, TRUE)"),
                               {"payload": '{"amount":100}'})
            self.db.migrate_drafts(connection)
            self.db.migrate_drafts(connection)
            row = connection.execute(text('SELECT id, status, payload, delivered, expanded FROM ledger_drafts')).one()
            self.assertEqual(tuple(row), ('old-draft', 'pending', '{"amount":100}', 1, 0))

    def test_low_quantity_revision_of_a_risky_proposal_still_needs_new_confirmation(self):
        self.propose(args={'items': [{'item': 'Maggi', 'quantity': 11}]})
        result = self.propose(args={'items': [{'item': 'Maggi', 'quantity': 2}]})
        self.assertEqual(result['status'], 'pending_confirmation')
        self.assertEqual(self.count(Sale), self.initial_sales)

    def test_correcting_a_repayment_cannot_create_advance_credit(self):
        repayment = self.tx.records.udhaar_paid('Sharma', 100)
        result = self.propose('correction', {'entry_id': repayment['entry_id'], 'new_value': 301})
        self.assertEqual(result['status'], 'not_saved')
        self.assertEqual(self.tx.records.udhaar_list('Sharma')['owes'], 200)

    def test_confirmation_batch_failure_rolls_back_every_proposal(self):
        self.tx.propose('credit', {'customer': 'Sharma', 'amount': 2500}, 'owner', 'one')
        self.tx.propose('delivery', {'items': [{'item': 'Maggi', 'quantity': 60}]}, 'owner', 'one')
        original = self.tx.apply
        def fail_repayment(session, kind, payload):
            if kind == 'delivery':
                raise RuntimeError('interrupted commit')
            return original(session, kind, payload)
        with patch.object(self.tx, 'apply', side_effect=fail_repayment):
            with self.assertRaisesRegex(RuntimeError, 'interrupted commit'):
                self.confirm()
        self.assertEqual(self.tx.records.udhaar_list('Sharma')['owes'], 300)
        with self.session() as session:
            self.assertEqual(session.scalar(select(func.count()).select_from(LedgerDraft).where(LedgerDraft.status == 'pending')), 2)
