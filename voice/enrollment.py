"""Create the local VoxLock reference from a guided microphone recording, or delete it.

Listening sessions already running switch over on their next chunk of audio (voice/pipeline.py watches version):
VoxLock and the owner check with a saved voice, GTCRN without one."""

from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np

from voice.audio import SAMPLE_RATE, to_wav
from voice.config import settings
from voice.vad import SpeechDetector

RECORDING_SECONDS = 20
MIN_SPEECH_SECONDS = 6
MAX_RECORDING_SECONDS = 25
version = 0  # goes up whenever the saved voice changes


def enroll(pcm: bytes) -> float:
    """Accept mono 16 kHz PCM16, save detected speech, and return its duration."""
    duration = len(pcm) / (SAMPLE_RATE * 2)
    if len(pcm) % 2 or not MIN_SPEECH_SECONDS <= duration <= MAX_RECORDING_SECONDS:
        raise ValueError(f"Record between {MIN_SPEECH_SECONDS} and {MAX_RECORDING_SECONDS} seconds of speech.")
    samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
    detector = SpeechDetector()
    clips = []
    for start in range(0, len(samples), 1600):
        clips.extend(segment.samples for segment in detector.feed(samples[start:start + 1600]))
    clips.extend(segment.samples for segment in detector.flush())
    if sum(map(len, clips)) < MIN_SPEECH_SECONDS * SAMPLE_RATE:
        raise ValueError(f"Not enough speech heard. Speak normally for at least {MIN_SPEECH_SECONDS} seconds in a quiet place.")
    speech = np.concatenate(clips)
    path = Path(settings["speaker_reference"])
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, suffix=".wav", delete=False) as recording:
            temporary = Path(recording.name)
            recording.write(to_wav(speech))
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    changed()
    return len(speech) / SAMPLE_RATE


def forget() -> bool:
    """Delete the saved voice. Returns whether there was one."""
    path = Path(settings["speaker_reference"])
    existed = path.is_file()
    path.unlink(missing_ok=True)
    changed()
    return existed


def changed():
    global version
    version += 1
