import unittest
from unittest.mock import Mock, patch

import numpy as np

from voice import pipeline
from voice.audio import SAMPLE_RATE
from voice.config import settings


class AddressedTurnTests(unittest.TestCase):
    """A turn is surely meant for kiro when "Kiro" was said or the talk key held; the agent may ignore the rest."""

    def setUp(self):
        with patch.object(pipeline, 'get_turn_detector', return_value=Mock(finished_chance=Mock(return_value=.9))), \
                patch.object(pipeline, 'audio_mode', return_value='gtcrn'), \
                patch.object(pipeline, 'Denoiser'), patch.object(pipeline, 'SpeechDetector'):
            self.voice = pipeline.VoicePipeline()
        self.voice.window_ends_at = float('inf')  # the window is open after kiro's reply
        self.speech = np.ones(SAMPLE_RATE, dtype=np.float32)

    def turn(self, text):
        with patch.object(pipeline, 'speech_to_text', return_value=text):
            self.voice.handle_sentence(self.speech)
        return next(e for e in self.voice.end_turn('finished') if e['type'] == 'turn')

    def test_only_turns_without_the_wake_word_or_talk_key_can_be_ignored(self):
        self.assertFalse(self.turn('भैया 20 रुपये और दो')['addressed'])
        self.assertTrue(self.turn('कीरो आज कितना बिका')['addressed'])
        self.voice.holding = True
        self.assertTrue(self.turn('आज कितना बिका')['addressed'])
        self.voice.holding = False
        self.assertFalse(self.turn('और 1 पारले-जी भी')['addressed'])  # the held key doesn't carry over to the next turn

    def test_speech_meant_for_someone_else_does_not_keep_the_window_open(self):
        self.voice.detector.speaking = False
        self.voice.detector.feed.return_value = []
        with patch.dict(settings, {'listen_until_silence_seconds': 15}):
            self.voice.open_window('kiro')                     # "Kiro" at 0s: open until 15s of silence
            self.voice.audio_seconds = 10
            self.voice.keep_window_open()                      # someone talks at 10s: the server can't tell yet
            self.assertEqual(self.voice.window_ends_at, 25)
            events = self.voice.turn_ignored()                 # the agent: that was for a customer
            self.assertEqual(self.voice.window_ends_at, 15)
            self.assertEqual(events[0]['seconds_left'], 5)
            self.voice.audio_seconds = 14.9
            closed = self.voice.feed(np.zeros(1600, dtype=np.float32))  # 15s since "Kiro": the window closes
        self.assertIsNone(self.voice.window_ends_at)
        self.assertTrue(any(e['message'].startswith('closed') for e in closed if e['type'] == 'log'))
