"""Text to speech with Sarvam: text in, audio bytes out."""

import base64
import io
import os
import wave

from dotenv import load_dotenv
from sarvamai import SarvamAI

load_dotenv()
client = SarvamAI(api_subscription_key=os.environ.get("SARVAM_API_KEY", ""))  # no key: voice stays off (server.py)

# Kiro's voice, shared with the streaming version (voice/tts_stream.py)
MODEL = "bulbul:v4-flash"
SPEAKER = "ritu_hi_conversation"
LANGUAGE = "hi-IN"
SPEECH_SAMPLE_RATE = 22050


def text_to_speech(text: str) -> bytes:
    """Returns WAV bytes."""
    response = client.text_to_speech.convert(
        text=text,
        language_code=LANGUAGE,
        model=MODEL,
        speaker=SPEAKER,
        speech_sample_rate=SPEECH_SAMPLE_RATE,
    )
    return base64.b64decode(response.audios[0])


def text_to_pcm(text: str) -> bytes:
    """Returns raw 16-bit mono samples at SPEECH_SAMPLE_RATE, the same format the streaming voice sends."""
    with wave.open(io.BytesIO(text_to_speech(text))) as wav:
        return wav.readframes(wav.getnframes())
