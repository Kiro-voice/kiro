import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from voice import pipeline
from voice.vad import Speech
from voice.config import settings


class ExtractionPipelineTests(unittest.TestCase):
    def test_voxlock_passes_all_extracted_speech_without_a_verification_gate(self):
        with patch.object(pipeline, 'get_turn_detector', return_value=Mock()), \
                patch.dict(settings, {'speaker_verification': False}), \
                patch.object(pipeline, 'audio_mode', return_value='voxlock'), \
                patch.object(pipeline, 'SpeakerExtractor') as extractor, \
                patch.object(pipeline, 'SpeechDetector') as vad:
            voice = pipeline.VoicePipeline()
        cleaned = np.ones(1600, dtype=np.float32) * .1
        extractor.return_value.clean.return_value = cleaned
        vad.return_value.feed.return_value = [Speech(0, cleaned)]
        with patch.object(voice, 'handle_sentence', return_value=[]) as handle:
            voice.feed(np.ones(1600, dtype=np.float32))
        np.testing.assert_array_equal(handle.call_args.args[0], cleaned)

    def test_missing_enrollment_uses_gtcrn(self):
        with tempfile.TemporaryDirectory() as folder, \
                patch.dict(settings, {'noise_suppression': 'auto', 'speaker_reference': str(Path(folder) / 'missing.wav')}), \
                patch.object(pipeline, 'get_turn_detector', return_value=Mock()), \
                patch.object(pipeline, 'Denoiser') as denoiser, \
                patch.object(pipeline, 'SpeakerExtractor') as extractor, \
                patch.object(pipeline, 'SpeechDetector'):
            voice = pipeline.VoicePipeline()
            self.assertEqual(voice.noise_suppression, 'gtcrn')
            self.assertIs(voice.denoiser, denoiser.return_value)
            self.assertTrue(any('no enrolled owner reference' in e['message'] for e in voice.startup_events()))
        extractor.assert_not_called()

    def test_deleting_the_voice_switches_a_running_session_to_gtcrn(self):
        with tempfile.TemporaryDirectory() as folder:
            reference = Path(folder) / 'owner.wav'
            reference.write_bytes(b'saved')
            with patch.dict(settings, {'noise_suppression': 'auto', 'speaker_reference': str(reference), 'speaker_verification': True}), \
                    patch.object(pipeline, 'get_turn_detector', return_value=Mock()), \
                    patch.object(pipeline, 'Denoiser') as denoiser, \
                    patch.object(pipeline, 'SpeakerExtractor'), patch.object(pipeline, 'SpeakerVerifier'), \
                    patch.object(pipeline, 'SpeechDetector') as vad:
                vad.return_value.feed.return_value = []
                vad.return_value.speaking = False
                voice = pipeline.VoicePipeline()
                self.assertEqual(voice.noise_suppression, 'voxlock')
                self.assertTrue(pipeline.enrollment.forget())
                events = voice.feed(np.zeros(1600, dtype=np.float32))
            self.assertEqual(voice.noise_suppression, 'gtcrn')
            self.assertIs(voice.denoiser, denoiser.return_value)
            self.assertIsNone(voice.verifier)
            self.assertIn('noise suppression now GTCRN', events[0]['message'])
            self.assertFalse(reference.exists())


class VerificationPipelineTests(unittest.TestCase):
    def setUp(self):
        with patch.object(pipeline, 'get_turn_detector', return_value=Mock()), \
                patch.object(pipeline, 'audio_mode', return_value='voxlock'), \
                patch.dict(settings, {'speaker_verification': True}), \
                patch.object(pipeline, 'SpeakerVerifier'), \
                patch.object(pipeline, 'SpeakerExtractor'), \
                patch.object(pipeline, 'SpeechDetector'):
            self.voice = pipeline.VoicePipeline(capture_audio=True)
        self.samples = np.ones(3 * 16000, dtype=np.float32) * .1
        self.voice.denoiser.clean.return_value = self.samples
        self.voice.denoiser.flush.return_value = np.zeros(0, dtype=np.float32)
        self.voice.detector.feed.return_value = [Speech(0, self.samples)]
        self.voice.detector.flush.return_value = []
        self.result = {'accepted': False, 'score': .2, 'threshold': .58,
                       'reason': 'owner not verified', 'elapsed_ms': 25, 'skipped': False}
        self.voice.verifier.verify.return_value = self.result

    def test_rejected_audio_never_reaches_wake_check_or_transcription(self):
        with patch.object(self.voice, 'handle_sentence') as handle:
            events = self.voice.feed(self.samples)
        handle.assert_not_called()
        inspected = next(e for e in events if e['type'] == 'inspection' and e['stage'] == 'verification')
        self.assertEqual(inspected['state'], 'fail')
        self.assertEqual(inspected['result']['score'], .2)
        self.assertIn('input', inspected['audio'])
        self.assertTrue(any(e.get('stage') == 'stt' and e.get('state') == 'skip' for e in events))

    def test_space_release_does_not_bypass_verification(self):
        self.voice.holding = True
        with patch.object(self.voice, 'handle_sentence') as handle:
            self.voice.talk_end()
        handle.assert_not_called()
        self.voice.verifier.verify.assert_called_once()

    def test_owner_clip_reaches_transcription_without_trimming(self):
        self.result['accepted'] = True
        with patch.object(self.voice, 'handle_sentence', return_value=[]) as handle:
            self.voice.feed(self.samples)
        np.testing.assert_array_equal(handle.call_args.args[0], self.samples)

    def test_short_clip_bypasses_verification_and_reaches_transcription_intact(self):
        self.voice.verifier = pipeline.SpeakerVerifier.__new__(pipeline.SpeakerVerifier)
        self.voice.verifier.threshold = .40
        self.voice.verifier.embedding = Mock()
        samples = self.samples[:16000]
        with patch.object(self.voice, 'handle_sentence', return_value=[]) as handle:
            events = self.voice.process_speech(Speech(0, samples), 'VAD speech boundary')
        np.testing.assert_array_equal(handle.call_args.args[0], samples)
        self.voice.verifier.embedding.assert_not_called()
        inspected = next(e for e in events if e['type'] == 'inspection' and e['stage'] == 'verification')
        self.assertEqual(inspected['state'], 'skip')
        self.assertIsNone(inspected['result']['score'])
        self.assertIn('bypassed', inspected['result']['reason'])
