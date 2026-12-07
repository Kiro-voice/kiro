"""Always-on listening: mic audio in, transcripts of sentences meant for kiro out.

Flow for each chunk of mic audio:
  noise suppression -> silence detection splits it into pieces of speech -> for each piece:
    - inside the listening window: transcribe it
    - otherwise: check for the wake word; if found, transcribe it and open the window
  The window closes after listen_until_silence_seconds with no speech (any speech restarts that count).
  Each transcribed piece joins the current turn. The turn model then listens to the whole turn:
    - sounds finished: after turn_finished_wait_seconds more silence the turn ends and its text goes to the agent
      (if the speaker starts talking again in that time, the turn carries on instead)
    - sounds unfinished: wait for more speech; after turn_wait_seconds of silence the turn ends anyway

While kiro is speaking (the page says so), each piece is only checked for the wake word: "Kiro" stops kiro
(an "interrupt" event) and starts a new turn; anything else is ignored. Holding Space also stops kiro.

Talk key (holding Space on the page): while it's held, every piece is transcribed without the wake word and
the turn model is skipped. Letting go ends the current piece and the turn right away.

Every step adds a log event, so the page can show exactly what happened.
"""

import math
import time

import numpy as np

from voice.audio import SAMPLE_RATE, to_wav, with_lead_in
from voice.config import settings
from voice.denoise import Denoiser
from voice.stt import speech_to_text
from voice.turn import TurnDetector
from voice.vad import SpeechDetector
from voice.wake import find_wake_word, local_whisper_available, only_wake_word, transcribe_locally, warm_up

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

turn_detector = TurnDetector()  # loaded once, shared by every connection
SOUNDS_FINISHED = "speaker sounds finished"


class VoicePipeline:
    def __init__(self):
        self.denoiser = Denoiser() if settings["noise_suppression"] == "gtcrn" else None
        self.detector = SpeechDetector()
        self.audio_seconds = 0.0    # how much audio we've heard; used as the clock
        self.window_ends_at = None  # None means the window is closed
        self.was_speaking = False
        self.turn_audio = []          # pieces of speech in the current turn
        self.turn_texts = []          # their transcripts
        self.turn_ends_at = None      # when an unfinished-sounding turn ends anyway; None if not waiting
        self.turn_end_reason = None   # why the turn will end when turn_ends_at comes
        self.holding = False          # talk key held
        self.kiro_speaking = False    # kiro's reply is playing on the page: only listen for "Kiro"
        if WAKE_MODE == "local":
            warm_up()

    def startup_events(self) -> list[dict]:
        wake_model = settings["local_whisper_model"] if WAKE_MODE == "local" else CLOUD_WAKE_MODELS[WAKE_MODE]
        events = [
            self.log("startup", f"transcripts: {settings['stt_provider']}"),
            self.log("startup", f"wake word check: {WAKE_MODE} ({wake_model}), words: {', '.join(settings['wake_words'])}"),
            self.log("startup", f"noise suppression: {self.noise_suppression_label()}"),
            self.log("startup", f"listening window: {self.window_label()}"),
            self.log("startup", f"turn model: {settings['turn_model']}, pause {settings['pause_seconds']}s, "
                                f"finished above {settings['turn_finished_above']}, max wait {settings['turn_wait_seconds']}s"),
        ]
        if FELL_BACK_TO_CLOUD:
            events.append(self.log("startup", "local Whisper isn't available on this machine, using Groq for the wake word"))
        return events

    @staticmethod
    def window_label() -> str:
        seconds = settings["listen_until_silence_seconds"]
        return "open until Stop" if seconds is None else f"closes after {seconds}s of silence"

    @staticmethod
    def noise_suppression_label() -> str:
        if settings["noise_suppression"] == "gtcrn":
            return "GTCRN (streaming, CPU)"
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
            if self.was_speaking and self.turn_end_reason == SOUNDS_FINISHED and not self.kiro_speaking:
                events.append(self.log("turn", "you kept talking: the turn continues"))

        # Speech, a held talk key, or a turn still waiting for more all keep the window open.
        if self.detector.speaking or sentences or self.holding or self.turn_ends_at is not None:
            self.keep_window_open()
        if self.window_ends_at is not None and self.audio_seconds >= self.window_ends_at:
            self.window_ends_at = None
            seconds = settings["listen_until_silence_seconds"]
            events.append(self.log("window", f"closed after {seconds}s of silence, say the wake word again"))

        for sentence in sentences:
            events.append(self.log("silence model", f"piece of speech ended, {len(sentence) / SAMPLE_RATE:.1f}s"))
            events += self.handle_sentence(sentence)

        waiting_over = self.turn_ends_at is not None and self.audio_seconds >= self.turn_ends_at
        if waiting_over and not self.holding and not self.detector.speaking:
            events += self.end_turn(self.turn_end_reason)
        return events

    def set_kiro_speaking(self, speaking: bool) -> list[dict]:
        if speaking:
            self.kiro_speaking = True
            return [self.log("interrupt", "kiro is speaking: say “Kiro” or hold Space to stop it")]
        if not self.kiro_speaking:  # already stopped by an interrupt; the speaker may be mid-sentence, keep it
            return []
        self.kiro_speaking = False
        self.detector.flush()  # drops a piece still being heard: most likely the tail of kiro's own voice
        if self.denoiser:
            self.denoiser.reset()
        self.was_speaking = False
        return [self.log("interrupt", "kiro finished speaking")]

    def interrupt(self, reason: str) -> list[dict]:
        """Stops kiro's reply: the page stops playing it and the server cancels the rest."""
        self.kiro_speaking = False
        return [{"type": "interrupt", "at": round(self.audio_seconds, 1), "reason": reason},
                self.log("interrupt", f"kiro stopped: {reason}")]

    def talk_start(self) -> list[dict]:
        self.holding = True
        return [self.log("talk key", "held: no wake word needed, the turn ends when it's released")]

    def talk_end(self) -> list[dict]:
        events = [self.log("talk key", "released")]
        sentences = self.detector.feed(self.denoiser.flush()) if self.denoiser else []
        sentences.extend(self.detector.flush())  # include the piece still being spoken, without waiting for silence
        for sentence in sentences:
            events.append(self.log("silence model", f"piece of speech ended by the talk key, {len(sentence) / SAMPLE_RATE:.1f}s"))
            events += self.handle_sentence(sentence)
        self.holding = False
        self.was_speaking = False
        if not self.turn_texts:
            return events + [self.log("talk key", "nothing heard")]
        return events + self.end_turn("talk key released")

    def handle_sentence(self, sentence: np.ndarray) -> list[dict]:
        if self.kiro_speaking:
            return self.check_for_stop(sentence)

        if self.holding:
            return [self.log("talk key", "held, no wake word needed")] + self.transcribe(sentence)

        if self.window_ends_at is not None:
            return [self.log("window", "open, no wake word needed")] + self.transcribe(sentence)

        if WAKE_MODE in CLOUD_WAKE_MODELS:
            start = time.time()
            text = cloud_speech_to_text(to_wav(with_lead_in(sentence)))
            events = [self.log("wake check", f"{WAKE_MODE} {CLOUD_WAKE_MODELS[WAKE_MODE]} heard “{text}” in {self.ms(start)} ms")]
            word = find_wake_word(text)
            if word is None:
                return events + [self.log("wake check", "no wake word, ignored")]
            return events + self.open_window(word) + [self.transcript(text)] + self.add_to_turn(sentence, text)

        start = time.time()
        heard = transcribe_locally(sentence)
        events = [self.log("wake check", f"local {settings['local_whisper_model']} heard “{heard}” in {self.ms(start)} ms")]
        word = find_wake_word(heard)
        if word is None:
            return events + [self.log("wake check", "no wake word, ignored")]
        return events + self.open_window(word) + self.transcribe(sentence)

    def check_for_stop(self, sentence: np.ndarray) -> list[dict]:
        """While kiro speaks: "Kiro" stops it, and what's said becomes the start of a new turn."""
        start = time.time()
        text = speech_to_text(to_wav(with_lead_in(sentence)))
        events = [self.log("wake check", f"while kiro speaks, {settings['stt_provider']} heard “{text}” in {self.ms(start)} ms")]
        word = find_wake_word(text)
        if word is None:
            return events + [self.log("wake check", "no “Kiro”, kiro keeps talking")]
        return (events + self.interrupt(f"you said “{word}”") + self.open_window(word) + [self.transcript(text)]
                + self.add_to_turn(sentence, text))

    def transcribe(self, sentence: np.ndarray) -> list[dict]:
        start = time.time()
        text = speech_to_text(to_wav(with_lead_in(sentence)))
        events = [self.log("transcript", f"{settings['stt_provider']} took {self.ms(start)} ms"), self.transcript(text)]
        return events + self.add_to_turn(sentence, text)

    def add_to_turn(self, sentence: np.ndarray, text: str) -> list[dict]:
        """Adds a transcribed piece to the turn, then asks the turn model if the speaker has finished."""
        self.turn_audio.append(sentence)
        self.turn_texts.append(text)
        if self.holding:
            return [self.log("turn", "talk key held, the turn continues until it's released")]
        if only_wake_word(" ".join(self.turn_texts)):  # a sentence must follow the wake word
            self.turn_ends_at = self.audio_seconds + settings["turn_wait_seconds"]
            self.turn_end_reason = f"no more speech for {settings['turn_wait_seconds']}s"
            return [self.log("turn", f"only the wake word so far, waiting up to {settings['turn_wait_seconds']}s for the sentence")]
        start = time.time()
        chance = turn_detector.finished_chance(np.concatenate(self.turn_audio))
        events = [self.log("turn", f"finished chance {chance:.2f} (took {self.ms(start)} ms)")]
        if chance > settings["turn_finished_above"]:
            # Not sent yet: the speaker may already be talking again (this piece took a moment to transcribe).
            wait = settings["turn_finished_wait_seconds"]
            self.turn_ends_at = self.audio_seconds + wait
            self.turn_end_reason = SOUNDS_FINISHED
            return events + [self.log("turn", f"sounds finished: sending after {wait}s more silence")]
        self.turn_ends_at = self.audio_seconds + settings["turn_wait_seconds"]
        self.turn_end_reason = f"no more speech for {settings['turn_wait_seconds']}s"
        return events + [self.log("turn", f"sounds unfinished, waiting up to {settings['turn_wait_seconds']}s for more")]

    def end_turn(self, reason: str) -> list[dict]:
        """Ends the turn and sends its full text on to the agent (unless only the wake word was said)."""
        text = " ".join(self.turn_texts)
        self.turn_audio, self.turn_texts, self.turn_ends_at, self.turn_end_reason = [], [], None, None
        if only_wake_word(text):
            return [self.log("turn", f"turn ended ({reason}) with only the wake word, nothing sent")]
        return [self.log("turn", f"turn ended: {reason}"), {"type": "turn", "at": round(self.audio_seconds, 1), "text": text}]

    def open_window(self, word: str) -> list[dict]:
        self.window_ends_at = math.inf
        self.keep_window_open()
        return [
            self.log("wake check", f"wake word “{word}” found"),
            self.log("window", f"opened, {self.window_label()}"),
            {"type": "wake", "seconds": None},  # no countdown on the page: the time restarts whenever you speak
        ]

    def keep_window_open(self):
        """Restarts the silence count (if the window is open)."""
        seconds = settings["listen_until_silence_seconds"]  # None: open until Stop
        if self.window_ends_at is not None and seconds is not None:
            self.window_ends_at = self.audio_seconds + seconds

    def log(self, stage: str, message: str) -> dict:
        return {"type": "log", "at": round(self.audio_seconds, 1), "stage": stage, "message": message}

    def transcript(self, text: str) -> dict:
        return {"type": "transcript", "at": round(self.audio_seconds, 1), "text": text}

    @staticmethod
    def ms(start: float) -> int:
        return round((time.time() - start) * 1000)
