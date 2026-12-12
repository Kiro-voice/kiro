import importlib
import os
import unittest
from unittest.mock import patch


class PaymentEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, {'DATABASE_URL': 'sqlite:///:memory:'}):
            cls.check = staticmethod(importlib.import_module('agent.payment_validation').validate_payments)

    def test_ordinary_cash_sale_can_use_catalogue_total(self):
        self.assertEqual(self.check({}, {}, '2 Maggi cash beche'), (None, []))

    def test_omitted_upi_or_explicit_cash_amount_cannot_use_cash_default(self):
        for text in ('Bill 350, 200 UPI mila', '350 bill, 200 cash diye', 'cash में 200 मिले'):
            error, _ = self.check({}, {}, text)
            self.assertEqual(error['reason'], 'payment_method_omitted')

    def test_invented_cash_remainder_and_wrong_numeric_amount_are_rejected(self):
        error, _ = self.check({'cash': 150, 'upi': 200}, {'cash': '150 cash', 'upi': '200 UPI'}, '350 bill, 200 UPI')
        self.assertEqual(error['reason'], 'payment_evidence_missing')
        error, _ = self.check({'upi': 350}, {'upi': '200 UPI'}, '350 bill, 200 UPI')
        self.assertEqual(error['reason'], 'payment_quote_mismatch')

    def test_quote_must_come_from_owner_and_contain_one_amount_and_method(self):
        for quote in ('350 UPI', '350 bill 200 UPI', '200'):
            error, _ = self.check({'upi': 200}, {'upi': quote}, '350 bill 200 UPI')
            self.assertIsNotNone(error)

    def test_mixed_language_native_digits_and_decimal_amounts(self):
        for amount, quote in [(200, '२०० रुपये यूपीआई'), (10.5, '10.50 cash'), (200, '২০০ টাকা ইউপিআই')]:
            mode = 'cash' if 'cash' in quote else 'upi'
            self.assertEqual(self.check({mode: amount}, {mode: quote}, quote), (None, []))

    def test_words_only_amount_and_implicit_upi_require_confirmation(self):
        error, risks = self.check({'upi': 200}, {'upi': 'दो सौ यूपीआई'}, 'दो सौ यूपीआई')
        self.assertIsNone(error)
        self.assertTrue(risks)
        error, risks = self.check({'upi': 30}, {'upi': 'UPI'}, '2 Maggi UPI beche')
        self.assertIsNone(error)
        self.assertTrue(risks)

    def test_currency_filler_does_not_break_correct_quote_but_partial_numbers_do(self):
        self.assertEqual(self.check({'upi': 200}, {'upi': '200 UPI'}, '200 रुपये UPI मिला'), (None, []))
        error, _ = self.check({'upi': 1}, {'upi': '1 UPI'}, '101 रुपये UPI मिला')
        self.assertEqual(error['reason'], 'payment_evidence_missing')

    def test_a_quote_not_in_the_owners_words_is_answered_with_their_own_word(self):
        error, _ = self.check({'items': [{'item': 'बिसलेरी', 'quantity': 2}], 'udhaar': 'rest', 'customer': 'यश'},
                              {'udhaar': 'उधार पे'}, 'यश के नाम पे 2 Bisleri उधार note कर लेना')
        self.assertEqual(error['reason'], 'payment_evidence_missing')
        self.assertIn('“उधार”', error['next'])
        self.assertEqual(self.check({'items': [{'item': 'बिसलेरी', 'quantity': 2}], 'udhaar': 'rest', 'customer': 'यश'},
                                    {'udhaar': 'उधार'}, 'यश के नाम पे 2 Bisleri उधार note कर लेना'), (None, []))

    def test_one_item_sold_two_ways_in_one_request_splits_by_quantity(self):
        text = '4 कोका-कोला और 1 अमूल बटर cash में बेचे और सौरव ने 2 अमूल बटर उधार लिए'
        cash = {'items': [{'item': 'कोका-कोला', 'quantity': 4}, {'item': 'अमूल बटर', 'quantity': 1}], 'cash': 'rest'}
        self.assertEqual(self.check(cash, {'cash': 'cash में'}, text, ['सौरव']), (None, []))
        udhaar = {'items': [{'item': 'अमूल बटर', 'quantity': 2}], 'udhaar': 'rest', 'customer': 'सौरव'}
        self.assertEqual(self.check(udhaar, {'udhaar': 'उधार लिए'}, text, ['कोका-कोला']), (None, []))
        error, _ = self.check({'items': udhaar['items'], 'customer': 'सौरव'}, {}, text)  # it can't drop its udhaar
        self.assertEqual(error['reason'], 'payment_method_omitted')

    def test_repayment_in_the_same_request_does_not_block_an_anonymous_cash_bill(self):
        items = [{'item': 'अमूल बटर', 'quantity': 1}, {'item': 'अमूल दूध', 'quantity': 1}]
        for text in ('Amul butter बिका है 1 और 1 दूध बिका है। और शर्मा जी अपने उधार में से ₹100 वापस कर गए हैं।',
                     'Amul butter bika aur Sharma ji ne udhaar ke 100 wapas kiye'):
            self.assertEqual(self.check({'items': items}, {}, text), (None, []))
        error, _ = self.check({'items': [{'item': 'मैगी', 'quantity': 2}]}, {}, '2 Maggi udhaar diye')
        self.assertEqual(error['reason'], 'payment_method_omitted')
