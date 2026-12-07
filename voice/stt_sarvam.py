"""Speech to text with Sarvam, preserving native scripts and English words."""

import os

from dotenv import load_dotenv
from sarvamai import SarvamAI

from store.records import shop_names

load_dotenv()
client = SarvamAI(api_subscription_key=os.environ.get("SARVAM_API_KEY", ""))  # no key: voice stays off (server.py)


def keyterms() -> list[str]:
    """Words Sarvam should listen out for: the wake word, the shop's items and customers (max 50, Sarvam's limit)."""
    items, customers = shop_names()
    return list(dict.fromkeys(["Kiro", "कीरो", "ಕಿರೋ", "கிரோ", "কিরো"]
                             + customers + [i.name_en for i in items] + [i.name for i in items]))[:50]


def speech_to_text(audio: bytes) -> str:
    response = client.speech_to_text.transcribe(
        file=("audio", audio),
        model="saaras:v4",
        mode="codemix",          # Indic words in native script, English words in Latin script
        language_code="unknown",  # allow language changes rather than forcing Hindi
        keyterms=keyterms(),
    )
    return response.transcript
