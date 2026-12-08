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

    async def test_routing_tools_usage_and_final_speech_are_forwarded_without_intermediate_text(self):
        async def stream(*args, **kwargs):
            yield {'type':'route','model':'sarvam-prism','specialists':['reports'],'probabilities':{'reports':.95},'uncertain':False,'elapsed_ms':50,'input_tokens':100}
            yield {'type':'specialist','name':'reports','tools':['check_stock']}
            yield {'type':'usage','model':'sarvam-105b-conversations','specialist':'reports','input_tokens':200,'output_tokens':30}
            yield {'type':'tool','name':'check_stock','specialist':'reports','arguments':{'item':'Maggi'},'result':'{"status":"ok","stock":30}'}
            yield {'type':'answer','text':'मैगी 30 पैकेट हैं।'}
        spoken = []
        @asynccontextmanager
        async def speech(on_audio):
            async def say(text):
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
        async def speech(on_audio):
            async def say(text):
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
        async def speech(on_audio):
            async def say(text):
                raise RuntimeError('TTS disconnected')
            yield SimpleNamespace(say=say)
        with patch.object(self.reply, 'graph', SimpleNamespace(astream=stream)), \
                patch.object(self.reply, 'speech_stream', speech), \
                patch.object(self.reply.trace, 'record'), \
                patch.object(self.reply.transactions, 'mark_delivered') as delivered:
            with self.assertRaisesRegex(RuntimeError, 'TTS disconnected'):
                _ = [event async for event in self.reply.reply_to_turn('udhaar',0,'owner')]
        delivered.assert_not_called()
