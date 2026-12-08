"""Optional owner check on complete, extracted speech clips before cloud ASR."""

import wave
from time import perf_counter

import numpy as np
import sherpa_onnx

from voice.audio import SAMPLE_RATE
from voice.denoise import Denoiser

MODEL_PATH = "models/speaker/3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx"
MIN_SECONDS = 1.5


def unit(vector):
    return vector / np.linalg.norm(vector)


class SpeakerVerifier:
    def __init__(self, reference: str, threshold: float):
        self.threshold = threshold
        self.extractor = sherpa_onnx.SpeakerEmbeddingExtractor(
            sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=MODEL_PATH, num_threads=1, provider="cpu")
        )
        with wave.open(reference, "rb") as recording:
            samples = np.frombuffer(recording.readframes(recording.getnframes()), dtype="<i2").astype(np.float32) / 32768
        # Clean the reference once, not the live VoxLock stream. Never reuse a
        # saved embedding that may belong to an earlier enrollment.
        cleaner = Denoiser()
        cleaned = [cleaner.clean(samples[i:i + 1600]) for i in range(0, len(samples), 1600)]
        samples = np.concatenate([*cleaned, cleaner.flush()])
        vectors = [self.embedding(piece) for piece in np.array_split(samples, max(1, len(samples) // (4 * SAMPLE_RATE)))]
        vectors = [vector for vector in vectors if vector is not None]
        if not vectors:
            raise ValueError("Record a longer, clear owner reference for verification")
        self.profile = unit(np.mean(vectors, axis=0))

    def embedding(self, samples):
        if len(samples) < MIN_SECONDS * SAMPLE_RATE or np.sqrt(np.mean(samples * samples)) < .0001:
            return None
        stream = self.extractor.create_stream()
        stream.accept_waveform(sample_rate=SAMPLE_RATE, waveform=np.ascontiguousarray(samples, dtype=np.float32))
        stream.input_finished()
        if not self.extractor.is_ready(stream):
            return None
        vector = np.asarray(self.extractor.compute(stream), dtype=np.float32)
        return unit(vector) if np.linalg.norm(vector) > 0 else None

    def verify(self, speech):
        start = perf_counter()
        samples = speech.samples
        skipped = len(samples) < MIN_SECONDS * SAMPLE_RATE
        vector = None if skipped else self.embedding(samples)
        score = float(np.clip(vector @ self.profile, -1, 1)) if vector is not None else None
        accepted = skipped or (score is not None and score >= self.threshold)
        reason = ("Clip under 1.5s; verification bypassed" if skipped else "owner match" if accepted
                  else "no usable speech to verify" if score is None else "owner not verified")
        return {"accepted": accepted, "score": score, "threshold": self.threshold,
                "reason": reason, "skipped": skipped, "speech_seconds": len(samples) / SAMPLE_RATE,
                "elapsed_ms": (perf_counter() - start) * 1000}
