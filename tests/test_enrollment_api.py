import importlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np
from fastapi.testclient import TestClient

from voice.audio import SAMPLE_RATE
from voice.vad import Speech
from voice.config import settings


class EnrollmentApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, {'DATABASE_URL': 'sqlite:///:memory:'}):
            cls.server = importlib.import_module('server')

    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.reference = Path(folder) / 'owner.wav'
        self.enterContext(patch.dict(settings, {'noise_suppression': 'auto', 'speaker_reference': str(self.reference)}))
        is_file = Path.is_file
        self.enterContext(patch('pathlib.Path.is_file', lambda p: str(p) == 'models/silero_vad.onnx' or is_file(p)))
        self.client = self.enterContext(TestClient(self.server.app))
        self.audio = (np.ones(8 * SAMPLE_RATE, dtype='<i2') * 1000).tobytes()

    def test_save_enrollment_changes_settings_from_gtcrn_to_voxlock(self):
        before = self.client.get('/settings').json()
        self.assertFalse(before['voice_enrolled'])
        self.assertEqual(before['noise_suppression'], 'gtcrn')
        detector = Mock()
        detector.feed.side_effect = lambda samples: [Speech(0, samples)]
        detector.flush.return_value = []
        with patch('voice.enrollment.SpeechDetector', return_value=detector), patch.dict(os.environ, {}, clear=True):
            response = self.client.post('/voice/enroll', content=self.audio, headers={'Content-Type': 'application/octet-stream'})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {'enrolled': True, 'speech_seconds': 8.0})
        after = self.client.get('/settings').json()
        self.assertTrue(after['voice_enrolled'])
        self.assertEqual(after['noise_suppression'], 'voxlock')
        self.assertEqual(after['enrollment_seconds'], 20)
        self.assertEqual(after['enrollment_min_speech_seconds'], 6)

    def test_deleting_the_voice_changes_settings_back_to_gtcrn(self):
        self.reference.write_bytes(b'saved')
        self.assertEqual(self.client.get('/settings').json()['noise_suppression'], 'voxlock')
        self.assertEqual(self.client.delete('/voice/enroll').json(), {'enrolled': False, 'deleted': True})
        after = self.client.get('/settings').json()
        self.assertFalse(after['voice_enrolled'])
        self.assertEqual(after['noise_suppression'], 'gtcrn')
        self.assertFalse(self.reference.exists())

    def test_invalid_recording_returns_actionable_error_without_creating_reference(self):
        response = self.client.post('/voice/enroll', content=b'x', headers={'Content-Type': 'application/octet-stream'})
        self.assertEqual(response.status_code, 400)
        self.assertIn('Record between', response.json()['detail'])
        self.assertFalse(self.reference.exists())

    def test_missing_vad_model_returns_setup_error(self):
        with patch('pathlib.Path.is_file', return_value=False):
            response = self.client.post('/voice/enroll', content=self.audio, headers={'Content-Type': 'application/octet-stream'})
        self.assertEqual(response.status_code, 503)
        self.assertIn('speech-detection model', response.json()['detail'])

    def test_browser_mode_remains_browser_after_enrollment(self):
        self.reference.touch()
        with patch.dict(settings, {'noise_suppression': 'browser'}):
            self.assertEqual(self.client.get('/settings').json()['noise_suppression'], 'browser')

    def test_optional_verification_model_is_required_only_when_enabled_with_voxlock(self):
        self.reference.touch()
        original = Path.is_file
        model = self.server.SPEAKER_MODEL_PATH
        with patch('pathlib.Path.is_file', lambda p: str(p) != model and original(p)):
            with patch.dict(settings, {'speaker_verification': True}):
                self.assertIn(f'owner filter file {model}', self.server.voice_missing())
            with patch.dict(settings, {'speaker_verification': False}):
                self.assertNotIn(f'owner filter file {model}', self.server.voice_missing())
            with patch.dict(settings, {'speaker_verification': True, 'noise_suppression': 'browser'}):
                self.assertNotIn(f'owner filter file {model}', self.server.voice_missing())
                self.assertFalse(self.client.get('/settings').json()['speaker_verification'])


if __name__ == '__main__':
    unittest.main()
