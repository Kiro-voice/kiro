"""Noise suppression with WebRTC (the same code Chrome uses), run in Python."""

import numpy as np
from pywebrtc_audio import AudioProcessor

from voice.audio import SAMPLE_RATE
from voice.config import settings


class Denoiser:
    def __init__(self):
        self.processor = AudioProcessor(
            sample_rate=SAMPLE_RATE,
            noise_suppression=True,
            ns_level=settings["noise_suppression_level"],
            high_pass_filter=True,   # removes low hum and fan rumble
            auto_gain_control=True,  # evens out loud and quiet speech
        )

    def clean(self, samples: np.ndarray) -> np.ndarray:
        return self.processor.process(samples)
