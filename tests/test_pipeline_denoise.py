import importlib
import os
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from voice.config import settings
from voice.denoise import MODEL_PATH


@unittest.skipUnless(Path(MODEL_PATH).is_file(), "Download the GTCRN model to run pipeline tests")
class PipelineDenoisingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Turn prediction is unrelated to these audio-path tests; do not load its model or touch shop data.
        with patch.dict(os.environ, {"DATABASE_URL": "sqlite:///:memory:"}), patch("voice.turn.TurnDetector"):
            cls.module = importlib.import_module("voice.pipeline")

    def setUp(self):
        with patch.dict(settings, {"noise_suppression": "gtcrn"}):
            self.pipeline = self.module.VoicePipeline()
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
        self.pipeline.detector.feed.return_value = [tail]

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
        with patch.dict(settings, {"noise_suppression": "browser"}), patch.object(self.module, "Denoiser") as denoiser:
            pipeline = self.module.VoicePipeline()
        self.assertIsNone(pipeline.denoiser)
        denoiser.assert_not_called()


if __name__ == "__main__":
    unittest.main()
