import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from voice.audio import SAMPLE_RATE
from voice.vad import Speech
from voice.config import audio_mode, settings
from voice import enrollment
from voice.enrollment import enroll, forget


class EnrollmentTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.reference = Path(folder) / 'voice' / 'owner.wav'
        self.enterContext(patch.dict(settings, {'speaker_reference': str(self.reference), 'noise_suppression': 'auto'}))
        self.audio = (np.ones(8 * SAMPLE_RATE, dtype='<i2') * 1000).tobytes()

    def test_valid_enrollment_creates_playable_reference_and_enables_extraction(self):
        detector = Mock()
        detector.feed.side_effect = lambda samples: [Speech(0, samples)]
        detector.flush.return_value = []
        with patch('voice.enrollment.SpeechDetector', return_value=detector):
            seconds = enroll(self.audio)
        self.assertEqual(seconds, 8)
        with wave.open(str(self.reference)) as recording:
            self.assertEqual((recording.getnchannels(), recording.getframerate(), recording.getsampwidth()), (1, SAMPLE_RATE, 2))
            self.assertEqual(recording.getnframes(), 8 * SAMPLE_RATE)
        self.assertEqual(audio_mode(), 'voxlock')
        self.assertEqual(list(self.reference.parent.iterdir()), [self.reference])

    def test_deleting_the_voice_returns_to_gtcrn(self):
        self.reference.parent.mkdir(parents=True)
        self.reference.write_bytes(b'saved')
        before = enrollment.version
        self.assertTrue(forget())
        self.assertEqual(audio_mode(), 'gtcrn')
        self.assertGreater(enrollment.version, before)
        self.assertFalse(forget())

    def test_invalid_sizes_are_rejected_before_loading_a_model(self):
        for data in (b'', b'x', b'\0\0' * SAMPLE_RATE, b'\0\0' * SAMPLE_RATE * 26):
            with self.subTest(length=len(data)), patch('voice.enrollment.SpeechDetector') as detector:
                with self.assertRaises(ValueError):
                    enroll(data)
                detector.assert_not_called()
        self.assertFalse(self.reference.exists())

    def test_silent_or_insufficient_speech_does_not_replace_existing_enrollment(self):
        self.reference.parent.mkdir()
        self.reference.write_bytes(b'previous enrollment')
        detector = Mock()
        detector.feed.return_value = []
        detector.flush.return_value = []
        with patch('voice.enrollment.SpeechDetector', return_value=detector):
            with self.assertRaisesRegex(ValueError, 'Not enough speech'):
                enroll(bytes(len(self.audio)))
        self.assertEqual(self.reference.read_bytes(), b'previous enrollment')

    def test_failed_write_does_not_replace_existing_reference(self):
        self.reference.parent.mkdir()
        self.reference.write_bytes(b'previous enrollment')
        detector = Mock()
        detector.feed.side_effect = lambda samples: [Speech(0, samples)]
        detector.flush.return_value = []
        with patch('voice.enrollment.SpeechDetector', return_value=detector), \
                patch('pathlib.Path.replace', side_effect=OSError('disk error')):
            with self.assertRaises(OSError):
                enroll(self.audio)
        self.assertEqual(self.reference.read_bytes(), b'previous enrollment')
        self.assertEqual(list(self.reference.parent.iterdir()), [self.reference])


if __name__ == '__main__':
    unittest.main()
