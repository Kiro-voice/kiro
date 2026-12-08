import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

import numpy as np

from voice.extract import SpeakerExtractor


class ReferenceTests(unittest.TestCase):
    def test_invalid_reference_cannot_silently_enroll_a_nearby_speaker(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "reference.wav"
            for rate, seconds, level in [(16000, 2, 1000), (8000, 4, 1000), (16000, 4, 0)]:
                with self.subTest(rate=rate, seconds=seconds, level=level):
                    with wave.open(str(path), "wb") as wav:
                        wav.setparams((1, 2, rate, 0, "NONE", "not compressed"))
                        wav.writeframes(np.full(rate * seconds, level, dtype="<i2").tobytes())
                    with patch("voice.extract.sherpa_onnx.OnlineSpeechDenoiser") as model:
                        with self.assertRaises(ValueError):
                            SpeakerExtractor(str(path))
                        model.assert_not_called()


if __name__ == "__main__":
    unittest.main()
