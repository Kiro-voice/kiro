"""Streaming target-speaker extraction using an explicit owner recording."""

import wave

import numpy as np
import sherpa_onnx

from voice.audio import SAMPLE_RATE

ENROLL_MODEL_PATH = "models/voxlock/voxlock_enroll.onnx"
CHUNK_MODEL_PATH = "models/voxlock/voxlock_chunk_int8.onnx"


class SpeakerExtractor:
    def __init__(self, reference: str):
        # VoxLock silently auto-enrolls from the mic if its reference is invalid.
        # Refuse that fallback: the first nearby speaker may be a customer.
        with wave.open(reference, "rb") as recording:
            if (recording.getnchannels(), recording.getframerate(), recording.getsampwidth()) != (1, SAMPLE_RATE, 2):
                raise ValueError("Owner reference must be mono 16 kHz PCM16 WAV")
            if recording.getnframes() < 3 * SAMPLE_RATE:
                raise ValueError("Owner reference needs at least three seconds")
            pcm = recording.readframes(recording.getnframes())
            if not np.any(np.frombuffer(pcm, dtype="<i2")):
                raise ValueError("Owner reference must contain audible audio")
        config = sherpa_onnx.OnlineSpeechDenoiserConfig(
            model=sherpa_onnx.OfflineSpeechDenoiserModelConfig(
                voxlock=sherpa_onnx.OfflineSpeechDenoiserVoxLockModelConfig(
                    enroll_model=ENROLL_MODEL_PATH, chunk_model=CHUNK_MODEL_PATH,
                    voice_sample=reference,
                ),
                num_threads=1, provider="cpu",
            )
        )
        self.processor = sherpa_onnx.OnlineSpeechDenoiser(config)

    def clean(self, samples: np.ndarray) -> np.ndarray:
        return np.asarray(self.processor(samples, SAMPLE_RATE).samples, dtype=np.float32)

    def flush(self) -> np.ndarray:
        tail = np.asarray(self.processor.flush().samples, dtype=np.float32)
        # VoxLock's native flush resets stream state while preserving the reference.
        return tail

    def reset(self):
        self.processor.reset()
