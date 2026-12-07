"""Streaming GTCRN noise reduction for one mic connection (16 kHz mono)."""

import numpy as np
import sherpa_onnx

from voice.audio import SAMPLE_RATE

MODEL_PATH = "models/gtcrn/gtcrn_simple.onnx"


class Denoiser:
    def __init__(self):
        config = sherpa_onnx.OnlineSpeechDenoiserConfig(
            model=sherpa_onnx.OfflineSpeechDenoiserModelConfig(
                gtcrn=sherpa_onnx.OfflineSpeechDenoiserGtcrnModelConfig(model=MODEL_PATH),
                num_threads=1, provider="cpu", debug=False,
            )
        )
        self.processor = sherpa_onnx.OnlineSpeechDenoiser(config)

    def clean(self, samples: np.ndarray) -> np.ndarray:
        return np.asarray(self.processor(samples, SAMPLE_RATE).samples, dtype=np.float32)

    def flush(self) -> np.ndarray:
        """Return the buffered tail, then start fresh for the next utterance."""
        tail = np.asarray(self.processor.flush().samples, dtype=np.float32)
        self.reset()
        return tail

    def reset(self):
        """Discard buffered audio, for example the tail of Kiro's own voice."""
        self.processor.reset()
