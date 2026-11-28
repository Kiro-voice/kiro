"""Text to speech with Sarvam: text in, WAV audio bytes out."""

import base64
import os

from dotenv import load_dotenv
from sarvamai import SarvamAI

load_dotenv()
client = SarvamAI(api_subscription_key=os.environ["SARVAM_API_KEY"])


def text_to_speech(text: str) -> bytes:
    response = client.text_to_speech.convert(
        text=text,
        language_code="hi-IN",
        model="bulbul:v4-flash",
        speaker="ritu_hi_conversation",
    )
    return base64.b64decode(response.audios[0])
