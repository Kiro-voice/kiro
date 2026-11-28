"""Always-on listening: mic audio in, transcripts of sentences meant for kiro out.

Flow for each chunk of mic audio:
  noise suppression -> silence detection splits it into sentences -> for each sentence:
    - inside the listening window: transcribe it
    - otherwise: check for the wake word; if found, transcribe it and open the window

Every step adds a log event, so the page can show exactly what happened.
"""

import time

import numpy as np

from voice.audio import SAMPLE_RATE, to_wav, with_lead_in
from voice.config import settings
from voice.denoise import Denoiser
from voice.stt import speech_to_text
from voice.vad import SpeechDetector
from voice.wake import find_wake_word, local_whisper_available, transcribe_locally, warm_up

# Use local Whisper for the wake word if asked and possible; otherwise fall back to Groq.
WAKE_MODE = settings["wake_word_mode"]
FELL_BACK_TO_CLOUD = WAKE_MODE == "local" and not local_whisper_available()
if FELL_BACK_TO_CLOUD:
    WAKE_MODE = "groq"

# Cloud wake modes send the whole sentence to a cloud service and look for the wake word in its transcript.
CLOUD_WAKE_MODELS = {"groq": settings["groq_model"], "sarvam": "saaras:v4"}
if WAKE_MODE == "groq":
    from voice.stt_groq import speech_to_text as cloud_speech_to_text
elif WAKE_MODE == "sarvam":
    from voice.stt_sarvam import speech_to_text as cloud_speech_to_text


class VoicePipeline:
    def __init__(self):
        self.denoiser = Denoiser() if settings["noise_suppression"] == "python" else None
        self.detector = SpeechDetector()
        self.audio_seconds = 0.0    # how much audio we've heard; used as the clock
        self.window_ends_at = None  # None means the window is closed
        self.was_speaking = False
        if WAKE_MODE == "local":
            warm_up()

    def startup_events(self) -> list[dict]:
        wake_model = settings["local_whisper_model"] if WAKE_MODE == "local" else CLOUD_WAKE_MODELS[WAKE_MODE]
        events = [
            self.log("startup", f"transcripts: {settings['stt_provider']}"),
            self.log("startup", f"wake word check: {WAKE_MODE} ({wake_model}), words: {', '.join(settings['wake_words'])}"),
            self.log("startup", f"noise suppression: {self.noise_suppression_label()}"),
            self.log("startup", f"listening window: {settings['listen_window_seconds']}s"),
        ]
        if FELL_BACK_TO_CLOUD:
            events.append(self.log("startup", "local Whisper isn't available on this machine, using Groq for the wake word"))
        return events

    @staticmethod
    def noise_suppression_label() -> str:
        if settings["noise_suppression"] == "python":
            return f"python (WebRTC, level {settings['noise_suppression_level']})"
        return "browser"

    def feed(self, samples: np.ndarray) -> list[dict]:
        """Takes 16 kHz float32 mic audio. Returns events for the page."""
        self.audio_seconds += len(samples) / SAMPLE_RATE
        if self.denoiser:
            samples = self.denoiser.clean(samples)
        sentences = self.detector.feed(samples)
        events = []

        if self.detector.speaking != self.was_speaking:
            self.was_speaking = self.detector.speaking
            events.append(self.log("silence model", "voice detected" if self.was_speaking else "silence"))

        if self.window_ends_at is not None and self.audio_seconds >= self.window_ends_at:
            self.window_ends_at = None
            events.append(self.log("window", "closed, say the wake word again"))

        for sentence in sentences:
            events.append(self.log("silence model", f"sentence ended, {len(sentence) / SAMPLE_RATE:.1f}s of speech"))
            events += self.handle_sentence(sentence)
        return events

    def handle_sentence(self, sentence: np.ndarray) -> list[dict]:
        if self.window_ends_at is not None:
            left = self.window_ends_at - self.audio_seconds
            return [self.log("window", f"open ({left:.0f}s left), no wake word needed")] + self.transcribe(sentence)

        if WAKE_MODE in CLOUD_WAKE_MODELS:
            start = time.time()
            text = cloud_speech_to_text(to_wav(with_lead_in(sentence)))
            events = [self.log("wake check", f"{WAKE_MODE} {CLOUD_WAKE_MODELS[WAKE_MODE]} heard “{text}” in {self.ms(start)} ms")]
            word = find_wake_word(text)
            if word is None:
                return events + [self.log("wake check", "no wake word, ignored")]
            return events + self.open_window(word) + [self.transcript(text)]

        start = time.time()
        heard = transcribe_locally(sentence)
        events = [self.log("wake check", f"local {settings['local_whisper_model']} heard “{heard}” in {self.ms(start)} ms")]
        word = find_wake_word(heard)
        if word is None:
            return events + [self.log("wake check", "no wake word, ignored")]
        return events + self.open_window(word) + self.transcribe(sentence)

    def transcribe(self, sentence: np.ndarray) -> list[dict]:
        start = time.time()
        text = speech_to_text(to_wav(with_lead_in(sentence)))
        return [self.log("transcript", f"{settings['stt_provider']} took {self.ms(start)} ms"), self.transcript(text)]

    def open_window(self, word: str) -> list[dict]:
        seconds = settings["listen_window_seconds"]
        self.window_ends_at = self.audio_seconds + seconds
        return [
            self.log("wake check", f"wake word “{word}” found"),
            self.log("window", f"opened for {seconds}s"),
            {"type": "wake", "seconds": seconds},
        ]

    def log(self, stage: str, message: str) -> dict:
        return {"type": "log", "at": round(self.audio_seconds, 1), "stage": stage, "message": message}

    def transcript(self, text: str) -> dict:
        return {"type": "transcript", "at": round(self.audio_seconds, 1), "text": text}

    @staticmethod
    def ms(start: float) -> int:
        return round((time.time() - start) * 1000)
