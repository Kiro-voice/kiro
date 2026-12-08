import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from voice.config import audio_mode, settings
from voice.vad import SpeechDetector


class AudioModeTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.reference = Path(folder) / 'owner.wav'
        self.enterContext(patch.dict(settings, {'noise_suppression': 'auto', 'speaker_reference': str(self.reference)}))

    def test_auto_falls_back_then_uses_enrollment_when_available(self):
        self.assertEqual(audio_mode(), 'gtcrn')
        self.reference.touch()
        self.assertEqual(audio_mode(), 'voxlock')
        self.reference.unlink()
        self.assertEqual(audio_mode(), 'gtcrn')

    def test_explicit_modes_always_win_even_when_enrolled(self):
        self.reference.touch()
        for mode in ('browser', 'gtcrn'):
            with self.subTest(mode=mode), patch.dict(settings, {'noise_suppression': mode}):
                self.assertEqual(audio_mode(), mode)

    def test_vad_uses_the_configured_pause_in_every_mode(self):
        for mode in ('auto', 'browser', 'gtcrn'):
            with self.subTest(mode=mode), patch.dict(settings, {'noise_suppression': mode, 'pause_seconds': .65}), \
                    patch('voice.vad.sherpa_onnx.VoiceActivityDetector', return_value=Mock()) as native:
                SpeechDetector()
                config = native.call_args.args[0]
                self.assertAlmostEqual(config.silero_vad.min_silence_duration, .65)
                self.assertEqual(config.silero_vad.max_speech_duration, 20)
