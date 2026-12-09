import importlib
import os
import unittest
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import patch


class ReplyEventsTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, {'DATABASE_URL': 'sqlite:///:memory:'}):
            cls.reply = importlib.import_module('agent.reply')

    def setUp(self):  # not the language saved in data/memory
        self.enterContext(patch.object(self.reply.language, 'current', return_value='hi-IN'))

    async def test_routing_tools_usage_and_final_speech_are_forwarded_without_intermediate_text(self):
        async def stream(*args, **kwargs):
            yield {'type':'route','model':'sarvam-prism','specialists':['reports'],'probabilities':{'reports':.95},'uncertain':False,'elapsed_ms':50,'input_tokens':100}
            yield {'type':'specialist','name':'reports','tools':['check_stock']}
            yield {'type':'usage','model':'sarvam-105b-conversations','specialist':'reports','input_tokens':200,'output_tokens':30}
            yield {'type':'tool','name':'check_stock','specialist':'reports','arguments':{'item':'Maggi'},'result':'{"status":"ok","stock":30}'}
            yield {'type':'answer','text':'मैगी 30 पैकेट हैं।'}
        spoken = []
        @asynccontextmanager
        async def speech(on_audio, language):
            async def say(text, language):
                spoken.append(text)
                await on_audio(bytes(100))
            yield SimpleNamespace(say=say)
        with patch.object(self.reply, 'graph', SimpleNamespace(astream=stream)), patch.object(self.reply, 'speech_stream', speech), \
                patch.object(self.reply.trace, 'record') as record:
            events = [event async for event in self.reply.reply_to_turn('Maggi kitni hai',0,'owner')]
        self.assertEqual(record.call_args_list[0].args[2]['type'],'request')
        self.assertEqual(spoken,['मैगी 30 पैकेट हैं।'])
        self.assertEqual(next(event['arguments'] for event in events if event['type']=='tool'),{'item':'Maggi'})
        self.assertTrue({'route','specialist','usage','model','tool','reply','audio'} <= {event['type'] for event in events})

    async def test_streamed_pieces_are_spoken_as_they_come_and_the_final_answer_is_not_repeated(self):
        async def stream(*args, **kwargs):
            yield {'type':'say','text':'मैगी 30 पैकेट हैं।'}
            yield {'type':'say_delta','text':'चीनी 5 '}
            yield {'type':'say_delta','text':'किलो है।'}
            yield {'type':'answer','text':'मैगी 30 पैकेट हैं। चीनी 5 किलो है।'}
        spoken = []
        @asynccontextmanager
        async def speech(on_audio, language):
            async def say(text, language):
                spoken.append(text)
            yield SimpleNamespace(say=say)
        with patch.object(self.reply, 'graph', SimpleNamespace(astream=stream)), patch.object(self.reply, 'speech_stream', speech), \
                patch.object(self.reply.trace, 'record'):
            _ = [event async for event in self.reply.reply_to_turn('stock batao',0,'owner')]
        self.assertEqual(spoken, ['मैगी 30 पैकेट हैं।', 'चीनी 5 किलो है।'])

    async def test_failed_readback_speech_does_not_enable_financial_confirmation(self):
        async def stream(*args, **kwargs):
            yield {'type':'answer', 'text':'सौ रुपये उधार लिख दूँ?'}
        @asynccontextmanager
        async def speech(on_audio, language):
            async def say(text, language):
                raise RuntimeError('TTS disconnected')
            yield SimpleNamespace(say=say)
        with patch.object(self.reply, 'graph', SimpleNamespace(astream=stream)), \
                patch.object(self.reply, 'speech_stream', speech), \
                patch.object(self.reply.trace, 'record'), \
                patch.object(self.reply.transactions, 'mark_delivered') as delivered:
            with self.assertRaisesRegex(RuntimeError, 'TTS disconnected'):
                _ = [event async for event in self.reply.reply_to_turn('udhaar',0,'owner')]
        delivered.assert_not_called()

    async def test_code_built_pieces_are_translated_into_the_chosen_language_and_voice(self):
        async def stream(*args, **kwargs):
            yield {'type':'say','text':'ठीक है, बिक्री सेव कर दी।'}
            yield {'type':'answer','text':'ठीक है, बिक्री सेव कर दी।'}
        spoken, languages = [], []
        @asynccontextmanager
        async def speech(on_audio, language):
            languages.append(language)
            async def say(text, language):
                spoken.append((text, language))
            yield SimpleNamespace(say=say)
        async def translate(text, code):
            return 'ಸರಿ, ಸೇಲ್ ಸೇವ್ ಮಾಡಿದ್ದೀನಿ.'
        with patch.object(self.reply, 'graph', SimpleNamespace(astream=stream)), patch.object(self.reply, 'speech_stream', speech), \
                patch.object(self.reply.language, 'current', return_value='kn-IN'), \
                patch.object(self.reply.language, 'translate', translate), patch.object(self.reply.trace, 'record'):
            _ = [event async for event in self.reply.reply_to_turn('2 मैगी बेचे', 0, 'owner')]
        self.assertEqual(languages, ['kn-IN'])
        self.assertEqual(spoken, [('ಸರಿ, ಸೇಲ್ ಸೇವ್ ಮಾಡಿದ್ದೀನಿ.', 'kn-IN')])

    async def test_changing_the_language_answers_in_the_new_one_without_repeating_what_was_said(self):
        chosen = ['hi-IN']
        async def stream(*args, **kwargs):
            yield {'type':'say','text':'ठीक है, बिक्री सेव कर दी।'}
            chosen[0] = 'en-IN'
            yield {'type':'tool','name':'set_reply_language','specialist':'memory','arguments':{'name':'English'},'result':'{}'}
            yield {'type':'say','text':'ठीक है, अब से मैं English में बात करूँगी।'}
            yield {'type':'answer','text':'ठीक है, बिक्री सेव कर दी। ठीक है, अब से मैं English में बात करूँगी।'}
        spoken, translated = [], []
        @asynccontextmanager
        async def speech(on_audio, language):
            async def say(text, language):
                spoken.append((text, language))
            yield SimpleNamespace(say=say)
        async def translate(text, code):
            translated.append(text)
            return 'Okay, from now on I will talk in English.'
        with patch.object(self.reply, 'graph', SimpleNamespace(astream=stream)), patch.object(self.reply, 'speech_stream', speech), \
                patch.object(self.reply.language, 'current', side_effect=lambda: chosen[0]), \
                patch.object(self.reply.language, 'translate', translate), patch.object(self.reply.trace, 'record'):
            _ = [event async for event in self.reply.reply_to_turn('2 मैगी बेचे और अब से English में बात करो', 0, 'owner')]
        self.assertEqual(translated, ['ठीक है, अब से मैं English में बात करूँगी।'])
        self.assertEqual(spoken, [('ठीक है, बिक्री सेव कर दी।', 'hi-IN'), ('Okay, from now on I will talk in English.', 'en-IN')])

    async def test_changing_back_to_hindi_mid_turn_switches_from_the_next_piece(self):
        chosen = ['bn-IN']
        async def stream(*args, **kwargs):
            yield {'type':'say','text':'ठीक है, बिक्री सेव कर दी।'}
            chosen[0] = 'hi-IN'
            yield {'type':'tool','name':'set_reply_language','specialist':'memory','arguments':{'name':'Hindi'},'result':'{}'}
            yield {'type':'say','text':'ठीक है, अब से मैं हिंदी में बात करूँगी।'}
            yield {'type':'answer','text':'ठीक है, बिक्री सेव कर दी। ठीक है, अब से मैं हिंदी में बात करूँगी।'}
        spoken = []
        @asynccontextmanager
        async def speech(on_audio, language):
            async def say(text, language):
                spoken.append((text, language))
            yield SimpleNamespace(say=say)
        async def translate(text, code):
            return 'ঠিক আছে, বিক্রি সেভ করেছি।'
        with patch.object(self.reply, 'graph', SimpleNamespace(astream=stream)), patch.object(self.reply, 'speech_stream', speech), \
                patch.object(self.reply.language, 'current', side_effect=lambda: chosen[0]), \
                patch.object(self.reply.language, 'translate', translate), patch.object(self.reply.trace, 'record'):
            _ = [event async for event in self.reply.reply_to_turn('1 मैगी बेची और अब से हिंदी में बात करो', 0, 'owner')]
        self.assertEqual(spoken, [('ঠিক আছে, বিক্রি সেভ করেছি।', 'bn-IN'), ('ठीक है, अब से मैं हिंदी में बात करूँगी।', 'hi-IN')])

    async def test_replies_the_model_wrote_in_the_chosen_language_are_not_translated(self):
        async def stream(*args, **kwargs):
            yield {'type':'say_delta','text':'ಇವತ್ತು 662 ರೂಪಾಯಿ '}
            yield {'type':'say_delta','text':'ಸೇಲ್ ಆಗಿದೆ.'}
            yield {'type':'say','text':'ನಮಸ್ಕಾರ!','native':True}
            yield {'type':'say','text':'माफ़ कीजिए, इसमें मैं मदद नहीं कर सकती।','native':True}  # the fixed refusal is Hindi
            yield {'type':'answer','text':'...'}
        spoken, translated = [], []
        @asynccontextmanager
        async def speech(on_audio, language):
            async def say(text, language):
                spoken.append(text)
            yield SimpleNamespace(say=say)
        async def translate(text, code):
            translated.append(text)
            return 'ಕ್ಷಮಿಸಿ, ಇದರಲ್ಲಿ ನಾನು ಸಹಾಯ ಮಾಡಕ್ಕಾಗಲ್ಲ.'
        with patch.object(self.reply, 'graph', SimpleNamespace(astream=stream)), patch.object(self.reply, 'speech_stream', speech), \
                patch.object(self.reply.language, 'current', return_value='kn-IN'), \
                patch.object(self.reply.language, 'translate', translate), patch.object(self.reply.trace, 'record'):
            _ = [event async for event in self.reply.reply_to_turn('ಇವತ್ತು ಎಷ್ಟು ಮಾರಾಟ ಆಯ್ತು', 0, 'owner')]
        self.assertEqual(translated, ['माफ़ कीजिए, इसमें मैं मदद नहीं कर सकती।'])
        self.assertEqual(spoken, ['ಇವತ್ತು 662 ರೂಪಾಯಿ ಸೇಲ್ ಆಗಿದೆ.', 'ನಮಸ್ಕಾರ!', 'ಕ್ಷಮಿಸಿ, ಇದರಲ್ಲಿ ನಾನು ಸಹಾಯ ಮಾಡಕ್ಕಾಗಲ್ಲ.'])

    async def test_an_empty_answer_says_nothing(self):
        async def stream(*args, **kwargs):
            yield {'type':'route','model':'sarvam-prism','specialists':['general'],'not_for_kiro':True,'probabilities':{},'uncertain':False,'elapsed_ms':50,'input_tokens':10}
            yield {'type':'answer','text':''}
        spoken = []
        @asynccontextmanager
        async def speech(on_audio, language):
            async def say(text, language):
                spoken.append(text)
            yield SimpleNamespace(say=say)
        with patch.object(self.reply, 'graph', SimpleNamespace(astream=stream)), patch.object(self.reply, 'speech_stream', speech), \
                patch.object(self.reply.trace, 'record'):
            _ = [event async for event in self.reply.reply_to_turn('भैया 20 रुपये और दो', 0, 'owner', addressed=False)]
        self.assertEqual(spoken, [])
