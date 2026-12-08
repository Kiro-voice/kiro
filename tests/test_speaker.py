import unittest
from unittest.mock import Mock

import numpy as np

from voice.audio import SAMPLE_RATE
from voice.speaker import SpeakerVerifier
from voice.vad import Speech


class SpeakerVerificationTests(unittest.TestCase):
    def setUp(self):
        self.verifier = SpeakerVerifier.__new__(SpeakerVerifier)
        self.verifier.threshold = .40
        self.verifier.profile = np.array([1., 0.])
        self.verifier.embedding = Mock(return_value=np.array([.8, .6]))

    def speech(self, seconds=3):
        return Speech(0, np.ones(int(seconds * SAMPLE_RATE), dtype=np.float32) * .1)

    def test_complete_clip_is_scored_including_its_ending(self):
        speech = self.speech(seconds=16)
        result = self.verifier.verify(speech)
        self.assertTrue(result['accepted'])
        self.assertFalse(result['skipped'])
        np.testing.assert_array_equal(self.verifier.embedding.call_args.args[0], speech.samples)

    def test_non_owner_and_unverifiable_long_clips_are_rejected(self):
        for vector in (np.array([.3, .95]), None):
            self.verifier.embedding.return_value = vector
            result = self.verifier.verify(self.speech())
            self.assertFalse(result['accepted'])
            self.assertFalse(result['skipped'])

    def test_short_clips_pass_without_running_the_model(self):
        for seconds in (.2, .5, 1., 1.5 - 1 / SAMPLE_RATE):
            with self.subTest(seconds=seconds):
                result = self.verifier.verify(self.speech(seconds))
                self.assertTrue(result['accepted'])
                self.assertTrue(result['skipped'])
                self.assertIsNone(result['score'])
        self.verifier.embedding.assert_not_called()

    def test_exactly_one_and_a_half_seconds_is_verified(self):
        self.verifier.embedding.return_value = np.array([.3, .95])
        result = self.verifier.verify(self.speech(1.5))
        self.assertFalse(result['skipped'])
        self.assertFalse(result['accepted'])
        self.verifier.embedding.assert_called_once()

    def test_model_receives_complete_audio_without_padding(self):
        self.verifier.extractor = Mock()
        self.verifier.extractor.is_ready.return_value = True
        self.verifier.extractor.compute.return_value = [1., 0.]
        speech = self.speech(seconds=1.5)
        vector = SpeakerVerifier.embedding(self.verifier, speech.samples)
        np.testing.assert_array_equal(vector, [1., 0.])
        stream = self.verifier.extractor.create_stream.return_value
        np.testing.assert_array_equal(stream.accept_waveform.call_args.kwargs['waveform'], speech.samples)

    def test_silent_long_clips_do_not_reach_embedding_model(self):
        self.verifier.extractor = Mock()
        self.assertIsNone(SpeakerVerifier.embedding(self.verifier, np.zeros(2 * SAMPLE_RATE, dtype=np.float32)))
        self.verifier.extractor.create_stream.assert_not_called()
