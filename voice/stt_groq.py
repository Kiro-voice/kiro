"""Speech to text with Groq's Whisper: audio bytes in, text out."""

import os

from dotenv import load_dotenv
from groq import Groq

from voice.config import settings

load_dotenv()
client = Groq(api_key=os.environ["GROQ_API_KEY"])


def speech_to_text(audio: bytes) -> str:
    response = client.audio.transcriptions.create(
        file=("audio.wav", audio),
        model=settings["groq_model"],
        language="hi",  # keeps Hindi in Hindi script instead of switching to Urdu script
    )
    return response.text.strip()
