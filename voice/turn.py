"""Turn detection: listens to how a turn sounds and says if the speaker has finished.

Uses indic-smart-turn (Pipecat Smart Turn v3 retrained on Indian languages):
https://huggingface.co/adimyth/indic-smart-turn
"""

from functools import cache

import numpy as np
import onnxruntime as ort
from transformers import WhisperFeatureExtractor

from voice.audio import SAMPLE_RATE
from voice.config import settings

SECONDS = 8  # the model only looks at the last 8 seconds of the turn


@cache
def get_turn_detector():
    """Load the shared model on first use, so importing the pipeline needs no model files."""
    return TurnDetector()


def prepare_audio(audio: np.ndarray) -> np.ndarray:
    size = SECONDS * SAMPLE_RATE
    return audio[-size:] if len(audio) > size else np.pad(audio, (size - len(audio), 0))


class TurnDetector:
    def __init__(self):
        # All CPU cores: faster on this Mac than CoreML, which runs only part of the model on the GPU.
        options = ort.SessionOptions()
        options.intra_op_num_threads = 0
        path = f"models/indic-smart-turn/indic-smart-turn-{settings['turn_model']}.onnx"
        self.session = ort.InferenceSession(path, options, providers=["CPUExecutionProvider"])
        self.features = WhisperFeatureExtractor(chunk_length=SECONDS)
        self.finished_chance(np.zeros(SAMPLE_RATE, dtype=np.float32))  # first run is slow, do it now

    def finished_chance(self, audio: np.ndarray) -> float:
        """Takes the whole turn's audio (16 kHz float32). Returns 0 to 1: how likely the speaker has finished."""
        size = SECONDS * SAMPLE_RATE
        audio = prepare_audio(audio)
        features = self.features(
            audio,
            sampling_rate=SAMPLE_RATE,
            return_tensors="np",
            padding="max_length",
            max_length=size,
            truncation=True,
            do_normalize=True,
        ).input_features.astype(np.float32)
        return float(self.session.run(None, {"input_features": features})[0][0, 0])
