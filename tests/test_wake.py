import unittest

from voice.wake import find_wake_word, only_wake_word


class WakeWordTests(unittest.TestCase):
    def test_greeting_before_wake_word_opens_listening(self):
        for text, expected in [
            ('Hey Kiro, show sales', 'kiro'),
            ('Hi, Kiro!', 'kiro'),
            ('HEY! HI, Kiro', 'kiro'),
            ('हाय, कीरो बिक्री बताओ', 'कीरो'),
            ('हे किरो', 'किरो'),
            ('Hey ki rau', 'kirau'),
            ('Kiro show sales', 'kiro'),
        ]:
            with self.subTest(text=text):
                self.assertEqual(find_wake_word(text), expected)

    def test_greeting_and_wake_word_alone_wait_for_a_command(self):
        for text in ('Hey Kiro', 'Hi, Kiro!', 'हे कीरो', 'Hey ki rau', 'Kiro kiro'):
            with self.subTest(text=text):
                self.assertTrue(only_wake_word(text))
        for text in ('Hey Kiro show sales', 'Hi Kiro 2 Maggi beche', 'hi', 'hey hi'):
            with self.subTest(text=text):
                self.assertFalse(only_wake_word(text))

    def test_greetings_without_wake_word_and_incidental_mentions_are_ignored(self):
        for text in ('hi', 'hey hi', 'Hi show sales', 'Sharma told Kiro about it', 'Hi Sharma Kiro', ''):
            with self.subTest(text=text):
                self.assertIsNone(find_wake_word(text))
