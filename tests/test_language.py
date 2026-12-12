import json
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

from langchain_core.messages import AIMessage

from agent import language, specialists
from agent.clarification import memory_reply
from agent.memory_tools import set_reply_language
from voice.config import settings


class LanguageTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(settings, {'memory_directory': directory}))

    def test_the_chosen_language_stays_until_the_owner_changes_it(self):
        self.assertEqual(language.current(), 'hi-IN')
        result = set_reply_language.invoke({'name': 'Kannada'})
        self.assertEqual(memory_reply(json.loads(result)), 'ठीक है, अब से मैं कन्नड़ में बात करूँगी।')
        self.assertEqual(language.current(), 'kn-IN')
        set_reply_language.invoke({'name': 'English'})
        self.assertEqual(language.current(), 'en-IN')

    def test_a_language_kiro_cant_speak_is_refused_and_the_current_one_stays(self):
        set_reply_language.invoke({'name': 'tamil'})
        result = json.loads(set_reply_language.invoke({'name': 'Kashmiri'}))
        self.assertEqual(result['status'], 'unsupported')
        reply = memory_reply(result)
        self.assertIn('नहीं बोल सकती', reply)
        self.assertIn('तमिल में ही', reply)
        self.assertEqual(language.current(), 'ta-IN')

    async def test_a_translation_that_changes_a_number_is_not_spoken(self):
        hindi = 'आज 2500 रुपये की बिक्री हुई।'
        for translated, spoken in [('Today sales were 2,500 rupees.', 'Today sales were 2,500 rupees.'),
                                   ('আজ ২৫০০ টাকার বিক্রি হয়েছে।', 'আজ ২৫০০ টাকার বিক্রি হয়েছে।'),
                                   ('Today sales were 2,000 rupees.', hindi)]:
            model = Mock(ainvoke=AsyncMock(return_value=AIMessage(translated)))
            with patch.object(specialists, 'model', return_value=model):
                self.assertEqual(await language.translate(hindi, 'en-IN'), spoken)

    async def test_hindi_and_failed_translations_stay_hindi(self):
        model = Mock(ainvoke=AsyncMock(side_effect=RuntimeError('offline')))
        with patch.object(specialists, 'model', return_value=model):
            self.assertEqual(await language.translate('ठीक है।', 'hi-IN'), 'ठीक है।')
            self.assertEqual(await language.translate('ठीक है।', 'ta-IN'), 'ठीक है।')
        model.ainvoke.assert_awaited_once()
