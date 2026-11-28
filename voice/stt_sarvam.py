"""Speech to text with Sarvam: audio bytes in, Roman (Hinglish) text out."""

import os

from dotenv import load_dotenv
from sarvamai import SarvamAI

load_dotenv()
client = SarvamAI(api_subscription_key=os.environ["SARVAM_API_KEY"])


def speech_to_text(audio: bytes) -> str:
    response = client.speech_to_text.transcribe(
        file=("audio", audio),
        model="saaras:v4",
        mode="translit",          # always return Roman script
        language_code="unknown",  # let Sarvam detect the language
    )
    return response.transcript
