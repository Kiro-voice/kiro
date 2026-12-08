import base64
import unittest
from unittest.mock import Mock, patch

import numpy as np

from voice import pipeline
from voice.audio import SAMPLE_RATE, to_wav
from voice.config import settings
from voice.inspection import Inspection
from voice.turn import prepare_audio
from voice.vad import Speech


class InspectionTests(unittest.TestCase):
    def test_original_audio_stays_aligned_when_denoiser_buffers_a_frame(self):
        trace = Inspection(True)
        original = np.array([.1, .2, .3, .4], dtype=np.float32)
        cleaned = original * .5
        trace.feed(original, cleaned[:2], .01)
        trace.feed(np.zeros(0, dtype=np.float32), cleaned[2:], .001)
        events = trace.speech(Speech(0, cleaned), 'gtcrn', 'test')
        self.assertEqual(base64.b64decode(events[0]['audio']['input']), to_wav(original))
        self.assertEqual(base64.b64decode(events[0]['audio']['output']), to_wav(cleaned))
        self.assertEqual(base64.b64decode(events[1]['audio']['output']), to_wav(cleaned))

    def test_reset_drops_only_the_unprocessed_original_tail(self):
        trace = Inspection(True)
        trace.feed(np.array([.1, .2], dtype=np.float32), np.array([.5], dtype=np.float32), .01)
        trace.reset_pending()
        trace.feed(np.array([.3], dtype=np.float32), np.array([.6], dtype=np.float32), .01)
        np.testing.assert_array_equal(trace.input, np.array([.1, .3], dtype=np.float32))

    def test_capture_off_keeps_results_without_retaining_recordings(self):
        trace = Inspection(False)
        audio = np.ones(1600, dtype=np.float32)
        trace.feed(audio, audio, .01)
        events = trace.speech(Speech(0, audio), 'voxlock', 'test')
        self.assertEqual(len(trace.input), 0)
        self.assertEqual(len(trace.output), 0)
        self.assertTrue(all('audio' not in event for event in events))
        self.assertEqual(events[0]['model'], 'VoxLock')

    def test_server_audio_history_is_bounded(self):
        trace = Inspection(True)
        audio = np.zeros(35 * SAMPLE_RATE, dtype=np.float32)
        trace.feed(audio, audio, 1)
        self.assertEqual(len(trace.input), 30 * SAMPLE_RATE)
        self.assertEqual(len(trace.output), 30 * SAMPLE_RATE)


class PipelineInspectionTests(unittest.TestCase):
    def setUp(self):
        turn = Mock()
        turn.finished_chance.return_value = .8
        with patch.object(pipeline, 'get_turn_detector', return_value=turn), \
                patch.object(pipeline, 'audio_mode', return_value='gtcrn'), \
                patch.object(pipeline, 'Denoiser'), patch.object(pipeline, 'SpeechDetector'):
            self.voice = pipeline.VoicePipeline(capture_audio=True)
        self.voice.detector.speaking = False
        self.original = np.ones(4 * SAMPLE_RATE, dtype=np.float32) * .2
        self.cleaned = self.original * .5
        self.voice.denoiser.clean.return_value = self.cleaned
        self.voice.detector.feed.return_value = [Speech(0, self.cleaned)]

    def test_actual_stt_input_transcript_wake_result_and_turn_score_are_reported_once(self):
        with patch.object(pipeline, 'cloud_speech_to_text', return_value='Kiro show sales') as stt, \
                patch.dict(settings, {'turn_finished_above': .7}):
            events = self.voice.feed(self.original)
        inspected = {event['stage']: event for event in events if event['type'] == 'inspection'}
        stt.assert_called_once()
        self.assertEqual(base64.b64decode(inspected['stt']['audio']['input']), stt.call_args.args[0])
        self.assertEqual(inspected['stt']['result']['transcript'], 'Kiro show sales')
        self.assertEqual(inspected['wake']['result']['matched_word'], 'kiro')
        self.assertEqual(inspected['turn']['result']['probability'], .8)
        self.assertEqual(inspected['turn']['result']['threshold'], .7)
        self.assertEqual(base64.b64decode(inspected['turn']['audio']['input']), to_wav(prepare_audio(self.cleaned)))
        self.assertTrue(all(event['clip_id'] == 1 for event in inspected.values()))

    def test_stt_failure_is_visible_and_does_not_reach_the_agent(self):
        with patch.object(pipeline, 'cloud_speech_to_text', side_effect=RuntimeError('quota exhausted')):
            events = self.voice.feed(self.original)
        stt = next(e for e in events if e.get('stage') == 'stt')
        self.assertEqual(stt['state'], 'fail')
        self.assertEqual(stt['result']['error'], 'quota exhausted')
        self.assertEqual(self.voice.turn_texts, [])
