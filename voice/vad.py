"""Silence detection with Silero VAD (via sherpa-onnx): finds where someone is speaking."""

from dataclasses import dataclass

import numpy as np
import sherpa_onnx

from voice.audio import SAMPLE_RATE
from voice.config import settings


@dataclass
class Speech:
    start: int
    samples: np.ndarray


class SpeechDetector:
    def __init__(self):
        config = sherpa_onnx.VadModelConfig()
        config.silero_vad.model = "models/silero_vad.onnx"
        config.silero_vad.min_silence_duration = settings["pause_seconds"]  # silence needed to finish a clip
        config.silero_vad.max_speech_duration = 20  # force a clip boundary during continuous speech
        config.sample_rate = SAMPLE_RATE
        self.window = config.silero_vad.window_size
        self.vad = sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=60)
        self.pending = np.zeros(0, dtype=np.float32)
        self.total_samples = 0
        self.origin = 0

    def feed(self, samples: np.ndarray) -> list[Speech]:
        """Add audio. Returns any sentences that just finished, as separate clips."""
        self.total_samples += len(samples)
        self.pending = np.concatenate([self.pending, samples])
        while len(self.pending) >= self.window:
            self.vad.accept_waveform(self.pending[: self.window])
            self.pending = self.pending[self.window :]

        return self.take_finished()

    def flush(self) -> list[Speech]:
        """Ends the current piece of speech now, without waiting for silence. Returns it (if any)."""
        if len(self.pending):
            self.vad.accept_waveform(np.pad(self.pending, (0, self.window - len(self.pending))))
            self.pending = np.zeros(0, dtype=np.float32)
        self.vad.flush()
        finished = self.take_finished()
        self.vad.reset()  # without this, the next audio produced an empty piece and a buffer error
        self.origin = self.total_samples
        return finished

    def take_finished(self) -> list[Speech]:
        finished = []
        while not self.vad.empty():
            finished.append(Speech(self.origin + self.vad.front.start, np.array(self.vad.front.samples, dtype=np.float32)))
            self.vad.pop()
        return finished

    @property
    def speaking(self) -> bool:
        """True while someone is currently talking."""
        return self.vad.is_speech_detected()
