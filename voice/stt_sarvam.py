"""Speech to text with Sarvam: audio bytes in, Devanagari text out (numbers as digits)."""

import os

from dotenv import load_dotenv
from sarvamai import SarvamAI

from store.records import shop_names

load_dotenv()
client = SarvamAI(api_subscription_key=os.environ.get("SARVAM_API_KEY", ""))  # no key: voice stays off (server.py)


def keyterms() -> list[str]:
    """Words Sarvam should listen out for: the wake word, the shop's items and customers (max 50, Sarvam's limit)."""
    items, customers = shop_names()
    return (["कीरो", "Kiro"] + [i.name for i in items] + customers)[:50]


def speech_to_text(audio: bytes) -> str:
    response = client.speech_to_text.transcribe(
        file=("audio", audio),
        model="saaras:v4",
        mode="transcribe",       # Hindi in Devanagari script; numbers come out as digits
        language_code="hi-IN",    # fixed to Hindi: guessing gave other scripts (e.g. Punjabi) on short pieces
        keyterms=keyterms(),
    )
    return response.transcript
