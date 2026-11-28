"""Silence detection with Silero VAD (via sherpa-onnx): finds where someone is speaking."""

import numpy as np
import sherpa_onnx

from voice.audio import SAMPLE_RATE
from voice.config import settings


class SpeechDetector:
    def __init__(self):
        config = sherpa_onnx.VadModelConfig()
        config.silero_vad.model = "models/silero_vad.onnx"
        config.silero_vad.min_silence_duration = settings["pause_seconds"]  # this much silence ends a piece of speech
        config.silero_vad.max_speech_duration = 20    # keeps clips under Sarvam's 30s limit
        config.sample_rate = SAMPLE_RATE
        self.window = config.silero_vad.window_size
        self.vad = sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=60)
        self.pending = np.zeros(0, dtype=np.float32)

    def feed(self, samples: np.ndarray) -> list[np.ndarray]:
        """Add audio. Returns any sentences that just finished, as separate clips."""
        self.pending = np.concatenate([self.pending, samples])
        while len(self.pending) >= self.window:
            self.vad.accept_waveform(self.pending[: self.window])
            self.pending = self.pending[self.window :]

        return self.take_finished()

    def flush(self) -> list[np.ndarray]:
        """Ends the current piece of speech now, without waiting for silence. Returns it (if any)."""
        self.vad.flush()
        finished = self.take_finished()
        self.vad.reset()  # without this, the next audio produced an empty piece and a buffer error
        return finished

    def take_finished(self) -> list[np.ndarray]:
        finished = []
        while not self.vad.empty():
            finished.append(np.array(self.vad.front.samples, dtype=np.float32))
            self.vad.pop()
        return finished

    @property
    def speaking(self) -> bool:
        """True while someone is currently talking."""
        return self.vad.is_speech_detected()
