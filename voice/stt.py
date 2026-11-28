"""Speech to text using the provider set in config.yaml (groq or sarvam)."""

from voice.config import settings

if settings["stt_provider"] == "groq":
    from voice.stt_groq import speech_to_text
else:
    from voice.stt_sarvam import speech_to_text

__all__ = ["speech_to_text"]
