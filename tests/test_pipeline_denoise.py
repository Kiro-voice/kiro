import unittest
from unittest.mock import Mock, patch

import numpy as np

from voice import pipeline
from voice.vad import Speech
from voice.config import settings


class PipelineDenoisingTests(unittest.TestCase):
    def setUp(self):
        with patch.dict(settings, {"noise_suppression": "gtcrn"}), \
                patch.object(pipeline, "get_turn_detector", return_value=Mock()), \
                patch.object(pipeline, "Denoiser"), patch.object(pipeline, "SpeechDetector"):
            self.pipeline = pipeline.VoicePipeline()
        self.pipeline.denoiser = Mock()
        self.pipeline.detector = Mock(speaking=False)
        self.pipeline.detector.feed.return_value = []
        self.pipeline.detector.flush.return_value = []

    def test_only_cleaned_audio_reaches_speech_detection(self):
        raw = np.ones(1600, dtype=np.float32)
        cleaned = np.zeros(1280, dtype=np.float32)
        self.pipeline.denoiser.clean.return_value = cleaned
        self.pipeline.feed(raw)
        np.testing.assert_array_equal(self.pipeline.detector.feed.call_args.args[0], cleaned)
        self.assertEqual(self.pipeline.audio_seconds, 0.1)

    def test_releasing_space_delivers_buffered_word_before_ending_turn(self):
        tail = np.ones(100, dtype=np.float32)
        self.pipeline.holding = True
        self.pipeline.denoiser.flush.return_value = tail
        self.pipeline.detector.feed.return_value = [Speech(0, tail)]

        def handle(sentence):
            self.assertTrue(self.pipeline.holding)
            np.testing.assert_array_equal(sentence, tail)
            self.pipeline.turn_texts.append("मैगी बेची")
            return []

        with patch.object(self.pipeline, "handle_sentence", side_effect=handle):
            events = self.pipeline.talk_end()
        self.pipeline.denoiser.flush.assert_called_once()
        logs = [e for e in events if e.get("stage") == "silence model"]
        self.assertEqual(len(logs), 1)
        self.assertIn("piece of speech ended by the talk key", logs[0]["message"])
        self.assertEqual([e["text"] for e in events if e["type"] == "turn"], ["मैगी बेची"])
        self.assertFalse(self.pipeline.holding)

    def test_playback_end_discards_echo_from_both_buffers(self):
        self.pipeline.kiro_speaking = True
        self.pipeline.set_kiro_speaking(False)
        self.pipeline.detector.flush.assert_called_once()
        self.pipeline.denoiser.reset.assert_called_once()

    def test_browser_mode_does_not_construct_gtcrn(self):
        with patch.dict(settings, {"noise_suppression": "browser"}), \
                patch.object(pipeline, "Denoiser") as denoiser, \
                patch.object(pipeline, "get_turn_detector", return_value=Mock()), \
                patch.object(pipeline, "SpeechDetector"):
            voice = pipeline.VoicePipeline()
        self.assertIsNone(voice.denoiser)
        denoiser.assert_not_called()


if __name__ == "__main__":
    unittest.main()
