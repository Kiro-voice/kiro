import unittest

from store.aliases import ALIASES
from store.names import best_match, similarity


class NameMatchingTests(unittest.TestCase):
    def test_aliases_resolve_to_existing_records(self):
        records = {name: object() for name in ALIASES}
        for name, aliases in ALIASES.items():
            for alias in (name, *aliases):
                with self.subTest(name=name, alias=alias):
                    self.assertIs(best_match(alias, records), records[name])

    def test_honorifics_and_mixed_scripts(self):
        for spoken in ("Sharma ji", "ಶರ್ಮಾ ಜಿ", "சர்மா ஜி", "শর্মা জি", "Sharma जी"):
            with self.subTest(spoken=spoken):
                self.assertEqual(similarity(spoken, "शर्मा जी"), 1)

    def test_similar_customers_stay_separate(self):
        for sharma in ("Sharma", "ಶರ್ಮಾ", "சர்மா", "শর্মা"):
            self.assertLess(similarity(sharma, "वर्मा जी"), 0.8)

    def test_small_spelling_errors_still_match(self):
        record = object()
        self.assertIs(best_match("Magi", {"मैगी": record}), record)
        self.assertIs(best_match("Sharrma", {"शर्मा जी": record}), record)

    def test_unknown_names_are_not_created_or_guessed(self):
        self.assertIsNone(best_match("Nandini Milk", {"अमूल दूध": object()}))
        self.assertIsNone(best_match("Suresh", {"रमेश": object()}))

    def test_ambiguous_records_need_clarification(self):
        self.assertIsNone(best_match("Sharma", {"शर्मा जी": object(), "Sharma": object()}))


if __name__ == "__main__":
    unittest.main()
