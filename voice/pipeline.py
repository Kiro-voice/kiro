"""Always-on listening: mic audio in, transcripts of sentences meant for kiro out.

Flow for each chunk of mic audio:
  noise reduction -> silence detection -> optional owner verification -> for each piece:
    - inside the listening window: transcribe it
    - otherwise: check for the wake word; if found, transcribe it and open the window
  The window closes after listen_until_silence_seconds with no speech (any speech restarts that count).
  It also opens when kiro finishes a reply, so the owner can answer without the wake word.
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

from voice import enrollment
from voice.audio import SAMPLE_RATE, to_wav, with_lead_in
from voice.config import audio_mode, settings
from voice.denoise import Denoiser
from voice.extract import SpeakerExtractor
from voice.inspection import Inspection
from voice.speaker import SpeakerVerifier
from voice.stt import speech_to_text
from voice.turn import get_turn_detector, prepare_audio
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

SOUNDS_FINISHED = "speaker sounds finished"


class VoicePipeline:
    def __init__(self, capture_audio: bool = False):
        self.inspection = Inspection(capture_audio)
        self.turn_detector = get_turn_detector()
        self.set_up_cleanup()
        self.detector = SpeechDetector()
        self.audio_seconds = 0.0    # mic audio duration; used as the clock
        self.window_ends_at = None  # None means the window is closed
        self.window_anchor = 0.0    # when kiro was last really involved (the wake word, or the end of its reply)
        self.was_speaking = False
        self.turn_audio = []          # pieces of speech in the current turn
        self.turn_texts = []          # their transcripts
        self.turn_clip_id = None
        self.turn_held = False        # the talk key was held for part of this turn
        self.turn_ends_at = None      # when an unfinished-sounding turn ends anyway; None if not waiting
        self.turn_end_reason = None   # why the turn will end when turn_ends_at comes
        self.holding = False          # talk key held
        self.kiro_speaking = False    # kiro's reply is playing on the page: only listen for "Kiro"
        if WAKE_MODE == "local":
            warm_up()

    def set_up_cleanup(self):
        """VoxLock and the owner check need the saved voice; without one, GTCRN. Done again whenever the voice is
        saved or deleted, so the change applies without restarting the mic."""
        self.voice_version = enrollment.version
        self.noise_suppression = audio_mode()
        if self.noise_suppression == "voxlock":
            self.denoiser = SpeakerExtractor(settings["speaker_reference"])
        else:
            self.denoiser = Denoiser() if self.noise_suppression == "gtcrn" else None
        self.verifier = (SpeakerVerifier(settings["speaker_reference"], settings["speaker_match_threshold"])
                         if self.noise_suppression == "voxlock" and settings["speaker_verification"] else None)

    def startup_events(self) -> list[dict]:
        wake_model = settings["local_whisper_model"] if WAKE_MODE == "local" else CLOUD_WAKE_MODELS[WAKE_MODE]
        events = [
            self.log("startup", f"transcripts: {settings['stt_provider']}"),
            self.log("startup", f"wake word check: {WAKE_MODE} ({wake_model}), words: {', '.join(settings['wake_words'])}"),
            self.log("startup", f"noise suppression: {self.noise_suppression_label()}"),
            self.log("startup", f"owner verification: {'CAM++' if self.verifier else 'off'}"),
            self.log("startup", f"listening window: {self.window_label()}"),
            self.log("startup", f"turn model: {settings['turn_model']}, pause "
                                f"{settings['pause_seconds']}s, "
                                f"finished above {settings['turn_finished_above']}, max wait {settings['turn_wait_seconds']}s"),
        ]
        if FELL_BACK_TO_CLOUD:
            events.append(self.log("startup", "local Whisper isn't available on this machine, using Groq for the wake word"))
        if settings["noise_suppression"] == "auto" and self.noise_suppression == "gtcrn":
            events.append(self.log("startup", "no enrolled owner reference; using GTCRN"))
        return events

    @staticmethod
    def window_label() -> str:
        seconds = settings["listen_until_silence_seconds"]
        return "open until Stop" if seconds is None else f"closes after {seconds}s of silence"

    def noise_suppression_label(self) -> str:
        if self.noise_suppression == "voxlock":
            return "VoxLock (streaming owner extraction, CPU)"
        if self.noise_suppression == "gtcrn":
            return "GTCRN (streaming, CPU)"
        return "browser"

    def feed(self, samples: np.ndarray) -> list[dict]:
        """Takes 16 kHz float32 mic audio. Returns events for the page."""
        switched = []
        if self.voice_version != enrollment.version:  # the owner's voice was saved or deleted while listening
            self.set_up_cleanup()
            switched.append(self.log("startup", f"saved voice changed: noise suppression now {self.noise_suppression_label()}, "
                                                f"owner verification {'CAM++' if self.verifier else 'off'}"))
        self.audio_seconds += len(samples) / SAMPLE_RATE
        original = samples
        start = time.perf_counter()
        if self.denoiser:
            samples = self.denoiser.clean(samples)
        self.inspection.feed(original, samples, time.perf_counter() - start)
        sentences = self.detector.feed(samples)
        events = switched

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

        for segment in sentences:
            events += self.process_speech(segment, "VAD speech boundary")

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
        self.inspection.reset_pending()
        self.was_speaking = False
        # The owner may need a moment to answer: listen without the wake word, counting silence from now,
        # not from before kiro's reply (which used up the count while kiro was thinking and speaking).
        self.window_ends_at = math.inf
        self.window_anchor = self.audio_seconds
        self.keep_window_open()
        return [self.log("interrupt", "kiro finished speaking"),
                self.log("window", f"open after kiro's reply, {self.window_label()}")]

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
        start = time.perf_counter()
        tail = self.denoiser.flush() if self.denoiser else np.zeros(0, dtype=np.float32)
        self.inspection.feed(np.zeros(0, dtype=np.float32), tail, time.perf_counter() - start)
        sentences = self.detector.feed(tail)
        sentences.extend(self.detector.flush())  # include the piece still being spoken, without waiting for silence
        for segment in sentences:
            events += self.process_speech(segment, "talk key released")
        self.holding = False
        self.was_speaking = False
        if not self.turn_texts:
            return events + [self.log("talk key", "nothing heard")]
        return events + self.end_turn("talk key released")

    def process_speech(self, segment, ended_by):
        events = self.inspection.speech(segment, self.noise_suppression, ended_by)
        label = "piece of speech ended by the talk key" if ended_by == "talk key released" else "piece of speech ended"
        events.append(self.log("silence model", f"{label}, {len(segment.samples) / SAMPLE_RATE:.1f}s"))
        if self.verifier:
            result = self.verifier.verify(segment)
            events.append(self.inspection.event("verification", "CAM++", result,
                state="skip" if result["skipped"] else "done" if result["accepted"] else "fail", elapsed_ms=result["elapsed_ms"],
                audio={"input": segment.samples, **({"output": segment.samples} if result["accepted"] else {})}))
            if not result["accepted"]:
                events.append(self.log("owner verification", f"{result['reason']}; not sent to Sarvam"))
                for stage in ("stt", "wake", "turn", "agent", "voice"):
                    events.append(self.inspection.event(stage, "Pipeline", {"reason": "Owner not verified"}, state="skip"))
                return events
        else:
            events.append(self.inspection.event("verification", "CAM++", {"reason": "Verification disabled"}, state="skip"))
        return events + self.handle_sentence(segment.samples)

    def recognize(self, sentence, transcriber, model):
        audio = to_wav(with_lead_in(sentence))
        start = time.perf_counter()
        try:
            text = transcriber(audio)
        except Exception as error:
            return None, self.inspection.event("stt", model, {"error": str(error)}, state="fail",
                elapsed_ms=(time.perf_counter() - start) * 1000, audio={"input": audio})
        return text, self.inspection.event("stt", model, {"transcript": text},
            elapsed_ms=(time.perf_counter() - start) * 1000, audio={"input": audio})

    def wake_result(self, text, word, action):
        return self.inspection.event("wake", "Wake-word rules", {
            "transcript": text, "matched_word": word, "action": action,
        })

    def handle_sentence(self, sentence: np.ndarray) -> list[dict]:
        if self.kiro_speaking:
            return self.check_for_stop(sentence)

        if self.holding:
            return [self.inspection.event("wake", "Wake-word rules", {"reason": "Space held"}, state="skip"),
                    self.log("talk key", "held, no wake word needed")] + self.transcribe(sentence)

        if self.window_ends_at is not None:
            return [self.inspection.event("wake", "Wake-word rules", {"reason": "Listening window already open"}, state="skip"),
                    self.log("window", "open, no wake word needed")] + self.transcribe(sentence)

        if WAKE_MODE in CLOUD_WAKE_MODELS:
            start = time.time()
            text, inspected = self.recognize(sentence, cloud_speech_to_text, CLOUD_WAKE_MODELS[WAKE_MODE])
            if text is None:
                return [inspected]
            events = [inspected, self.log("wake check", f"{WAKE_MODE} {CLOUD_WAKE_MODELS[WAKE_MODE]} heard “{text}” in {self.ms(start)} ms")]
            word = find_wake_word(text)
            events.append(self.wake_result(text, word, "open listening window" if word else "ignore"))
            if word is None:
                return events + [self.log("wake check", "no wake word, ignored")]
            return events + self.open_window(word) + [self.transcript(text)] + self.add_to_turn(sentence, text)

        start = time.time()
        heard = transcribe_locally(sentence)
        head = with_lead_in(sentence[:int(settings["wake_check_seconds"] * SAMPLE_RATE)])
        events = [self.inspection.event("stt", settings["local_whisper_model"],
            {"transcript": heard, "purpose": "local wake check"}, elapsed_ms=self.ms(start), audio={"input": head}),
            self.log("wake check", f"local {settings['local_whisper_model']} heard “{heard}” in {self.ms(start)} ms")]
        word = find_wake_word(heard)
        events.append(self.wake_result(heard, word, "open listening window" if word else "ignore"))
        if word is None:
            return events + [self.log("wake check", "no wake word, ignored")]
        return events + self.open_window(word) + self.transcribe(sentence)

    def check_for_stop(self, sentence: np.ndarray) -> list[dict]:
        """While kiro speaks: "Kiro" stops it, and what's said starts a new turn."""
        start = time.time()
        text, inspected = self.recognize(sentence, speech_to_text, CLOUD_WAKE_MODELS[settings["stt_provider"]])
        if text is None:
            return [inspected]
        events = [inspected, self.log("wake check", f"while kiro speaks, {settings['stt_provider']} heard “{text}” in {self.ms(start)} ms")]
        word = find_wake_word(text)
        events.append(self.wake_result(text, word, "interrupt reply" if word else "keep speaking"))
        if word is None:
            return events + [self.log("wake check", "no “Kiro”, kiro keeps talking")]
        return (events + self.interrupt(f"you said “{word}”") + self.open_window(word) + [self.transcript(text)]
                + self.add_to_turn(sentence, text))

    def transcribe(self, sentence: np.ndarray) -> list[dict]:
        start = time.time()
        text, inspected = self.recognize(sentence, speech_to_text, CLOUD_WAKE_MODELS[settings["stt_provider"]])
        if text is None:
            return [inspected]
        events = [inspected, self.log("transcript", f"{settings['stt_provider']} took {self.ms(start)} ms"), self.transcript(text)]
        return events + self.add_to_turn(sentence, text)

    def add_to_turn(self, sentence: np.ndarray, text: str) -> list[dict]:
        """Adds a transcribed piece to the turn, then asks the turn model if the speaker has finished."""
        self.turn_clip_id = self.inspection.clip_id
        self.turn_audio.append(sentence)
        self.turn_texts.append(text)
        self.turn_held = self.turn_held or self.holding
        if self.holding:
            return [self.inspection.event("turn", "Turn rules", {"reason": "Space held; release ends the turn"}, state="skip"),
                    self.log("turn", "talk key held, the turn continues until it's released")]
        if only_wake_word(" ".join(self.turn_texts)):  # a sentence must follow the wake word
            self.turn_ends_at = self.audio_seconds + settings["turn_wait_seconds"]
            self.turn_end_reason = f"no more speech for {settings['turn_wait_seconds']}s"
            return [self.inspection.event("turn", "Turn rules", {"reason": "Only the wake word; waiting for a command"}, state="skip"),
                    self.log("turn", f"only the wake word so far, waiting up to {settings['turn_wait_seconds']}s for the sentence")]
        start = time.time()
        audio = np.concatenate(self.turn_audio)
        chance = self.turn_detector.finished_chance(audio)
        events = [self.inspection.event("turn", f"indic-smart-turn {settings['turn_model']}", {
            "probability": chance, "threshold": settings["turn_finished_above"],
            "decision": "finished" if chance > settings["turn_finished_above"] else "unfinished",
            "speech_pieces": len(self.turn_audio),
        }, elapsed_ms=self.ms(start), audio={"input": prepare_audio(audio)} if self.inspection.capture_audio else None),
            self.log("turn", f"finished chance {chance:.2f} (took {self.ms(start)} ms)")]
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
        # Meant for kiro for sure: "Kiro" was said or the talk key held. Otherwise (the window was open) the agent
        # may decide the owner was talking to someone else and stay quiet.
        addressed = self.turn_held or find_wake_word(text) is not None
        self.turn_audio, self.turn_texts, self.turn_ends_at, self.turn_end_reason = [], [], None, None
        self.turn_held = False
        if only_wake_word(text):
            return [self.log("turn", f"turn ended ({reason}) with only the wake word, nothing sent")]
        return [self.log("turn", f"turn ended: {reason}"),
                {"type": "turn", "at": round(self.audio_seconds, 1), "text": text, "clip_id": self.turn_clip_id, "addressed": addressed}]

    def open_window(self, word: str) -> list[dict]:
        self.window_ends_at = math.inf
        self.window_anchor = self.audio_seconds
        self.keep_window_open()
        return [
            self.log("wake check", f"wake word “{word}” found"),
            self.log("window", f"opened, {self.window_label()}"),
            {"type": "wake", "seconds": None},  # no countdown on the page: the time restarts whenever you speak
        ]

    def turn_ignored(self) -> list[dict]:
        """The agent found the last turn was meant for someone else: its speech shouldn't have kept the window open.
        The count goes back to running from when kiro was last involved; speech still going on keeps it open as usual."""
        seconds = settings["listen_until_silence_seconds"]
        if self.window_ends_at is None or seconds is None:
            return []
        self.window_ends_at = self.window_anchor + seconds
        left = max(0.0, self.window_ends_at - self.audio_seconds)
        return [{**self.log("window", f"that wasn't for kiro: {left:.0f}s left before the wake word is needed"),
                 "seconds_left": round(left, 1)}]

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
