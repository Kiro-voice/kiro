import unittest
from pathlib import Path

import numpy as np

from voice.audio import SAMPLE_RATE
from voice.denoise import Denoiser, MODEL_PATH


@unittest.skipUnless(Path(MODEL_PATH).is_file(), "Download the GTCRN model to run audio tests")
class DenoiserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        noise = np.random.default_rng(7).normal(0, 0.03, 16037)
        cls.audio = (noise + 0.1 * np.sin(np.arange(16037) * 0.1)).astype(np.float32)

    def process(self, denoiser, audio, chunk_size):
        chunks = [denoiser.clean(audio[i:i + chunk_size]) for i in range(0, len(audio), chunk_size)]
        return np.concatenate([*chunks, denoiser.flush()])

    def test_chunk_boundaries_do_not_change_audio(self):
        whole = self.process(Denoiser(), self.audio, len(self.audio))
        for size in (127, 1600):  # short fragments and the browser's 100 ms packets
            with self.subTest(size=size):
                streamed = self.process(Denoiser(), self.audio, size)
                self.assertEqual(len(streamed), len(self.audio))
                np.testing.assert_allclose(streamed, whole, atol=1e-6)
                self.assertTrue(np.isfinite(streamed).all())

    def test_flush_keeps_last_partial_frame_and_starts_fresh(self):
        denoiser = Denoiser()
        output = denoiser.clean(self.audio[:100])
        tail = denoiser.flush()
        self.assertEqual(len(output) + len(tail), 100)
        self.assertEqual(len(denoiser.flush()), 0)
        after_flush = self.process(denoiser, self.audio, 1600)
        fresh = self.process(Denoiser(), self.audio, 1600)
        np.testing.assert_allclose(after_flush, fresh, atol=1e-6)

    def test_reset_discards_previous_speaker_audio(self):
        denoiser = Denoiser()
        denoiser.clean(self.audio)
        denoiser.reset()
        silence = np.zeros(SAMPLE_RATE, dtype=np.float32)
        actual = self.process(denoiser, silence, 1600)
        expected = self.process(Denoiser(), silence, 1600)
        np.testing.assert_allclose(actual, expected, atol=1e-6)


if __name__ == "__main__":
    unittest.main()
