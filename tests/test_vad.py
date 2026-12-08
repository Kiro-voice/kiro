import unittest
from unittest.mock import Mock, patch

import numpy as np

from voice.vad import SpeechDetector


class FlushTests(unittest.TestCase):
    def test_speech_offsets_remain_global_after_a_flush(self):
        native = Mock()
        native.empty.return_value = True
        with patch('voice.vad.sherpa_onnx.VoiceActivityDetector', return_value=native):
            detector = SpeechDetector()
        detector.feed(np.ones(100, dtype=np.float32))
        detector.flush()
        native.front.start = 0
        native.front.samples = np.ones(512, dtype=np.float32)
        native.empty.side_effect = [False, True]
        segment = detector.feed(np.ones(512, dtype=np.float32))[0]
        self.assertEqual(segment.start, 100)
        self.assertEqual(len(segment.samples), 512)

    def test_release_delivers_partial_frame_and_does_not_leak_it_into_next_recording(self):
        native = Mock()
        native.empty.return_value = True
        with patch('voice.vad.sherpa_onnx.VoiceActivityDetector', return_value=native):
            detector = SpeechDetector()
        detector.feed(np.ones(100, dtype=np.float32))
        native.accept_waveform.assert_not_called()
        detector.flush()
        first = native.accept_waveform.call_args.args[0]
        np.testing.assert_array_equal(first[:100], np.ones(100))
        self.assertFalse(first[100:].any())
        self.assertEqual(len(detector.pending), 0)
        detector.feed(np.zeros(detector.window, dtype=np.float32))
        self.assertFalse(native.accept_waveform.call_args.args[0].any())


if __name__ == '__main__':
    unittest.main()
