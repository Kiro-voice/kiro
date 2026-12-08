"""Bounded, per-connection audio previews and actual pipeline results for the UI."""

import base64

import numpy as np

from voice.audio import SAMPLE_RATE, to_wav

MODELS = {"voxlock": "VoxLock", "gtcrn": "GTCRN", "browser": "Browser cleanup"}


class Inspection:
    def __init__(self, capture_audio: bool = False):
        self.capture_audio = capture_audio
        self.clip_id = 0
        self.samples = 0
        self.input = np.zeros(0, dtype=np.float32)
        self.output = np.zeros(0, dtype=np.float32)
        self.pending = np.zeros(0, dtype=np.float32)
        self.cleanup_seconds = 0.0
        self.chunks = 0

    def feed(self, original: np.ndarray, cleaned: np.ndarray, elapsed: float):
        self.samples += len(cleaned)
        self.cleanup_seconds += elapsed
        self.chunks += 1
        if not self.capture_audio:
            return
        # Streaming denoisers hold a partial frame. Pair output with the same
        # original samples, not simply with the most recent microphone packet.
        self.pending = np.concatenate([self.pending, original])
        count = len(cleaned)
        self.input = np.concatenate([self.input, self.pending[:count]])[-30 * SAMPLE_RATE:]
        self.output = np.concatenate([self.output, cleaned])[-30 * SAMPLE_RATE:]
        self.pending = self.pending[count:]

    def reset_pending(self):
        """Discard original samples whose matching denoiser frame was reset."""
        self.pending = np.zeros(0, dtype=np.float32)

    def event(self, stage: str, model: str, result: dict, *, state="done", elapsed_ms=None, audio=None) -> dict:
        event = {"type": "inspection", "clip_id": self.clip_id, "stage": stage,
                 "model": model, "state": state, "result": result}
        if elapsed_ms is not None:
            event["elapsed_ms"] = round(elapsed_ms, 2)
        if self.capture_audio and audio:
            event["audio"] = {
                name: base64.b64encode(to_wav(value) if isinstance(value, np.ndarray) else value).decode("ascii")
                for name, value in audio.items()
            }
        return event

    def speech(self, segment, mode: str, ended_by: str) -> list[dict]:
        self.clip_id += 1
        audio = None
        result = {"mode": mode, "streaming": True,
                  "average_chunk_ms": round(self.cleanup_seconds * 1000 / max(1, self.chunks), 2)}
        if self.capture_audio:
            base = self.samples - len(self.output)
            start = max(base, segment.start - SAMPLE_RATE // 2)
            end = min(self.samples, segment.start + len(segment.samples) + SAMPLE_RATE // 2)
            audio = {"input": self.input[start - base:end - base], "output": self.output[start - base:end - base]}
            result.update(preview_start_seconds=start / SAMPLE_RATE, preview_end_seconds=end / SAMPLE_RATE)
        if mode == "browser":
            result["note"] = "Browser cleanup happens before the server; both previews show browser microphone input."
        return [
            self.event("cleanup", MODELS[mode], result, state="skip" if mode == "browser" else "done", audio=audio),
            self.event("silence", "Silero VAD", {"speech_start_seconds": segment.start / SAMPLE_RATE,
                "speech_seconds": len(segment.samples) / SAMPLE_RATE, "ended_by": ended_by},
                audio={"output": segment.samples}),
        ]
