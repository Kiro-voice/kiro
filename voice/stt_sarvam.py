"""Speech to text with Sarvam: audio bytes in, Devanagari text out (numbers as digits)."""

import os

from dotenv import load_dotenv
from sarvamai import SarvamAI

load_dotenv()
client = SarvamAI(api_subscription_key=os.environ["SARVAM_API_KEY"])


def speech_to_text(audio: bytes) -> str:
    response = client.speech_to_text.transcribe(
        file=("audio", audio),
        model="saaras:v4",
        mode="transcribe",       # Hindi in Devanagari script; numbers come out as digits
        language_code="hi-IN",    # fixed to Hindi: guessing gave other scripts (e.g. Punjabi) on short pieces
    )
    return response.transcript
