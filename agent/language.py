"""The one language kiro replies in, until the owner asks for another.

The owner may speak any language; speech-to-text understands them all. Kiro answers in the language the owner chose
by voice ("अब से English में बात करो"), saved in memory (data/memory/preferences.md), and Hindi until then. The
agents, read-backs and their checks all work in Hindi; the finished reply is translated just before it is spoken,
so the ledger checks stay in one language.
"""

import re

from langchain_core.messages import HumanMessage, SystemMessage

from agent import memory

HINDI = "hi-IN"
# Sarvam's voice languages: name -> (code, name as kiro says it in Hindi)
LANGUAGES = {"Hindi": ("hi-IN", "हिंदी"), "English": ("en-IN", "English"), "Bengali": ("bn-IN", "बंगाली"),
             "Kannada": ("kn-IN", "कन्नड़"), "Tamil": ("ta-IN", "तमिल"), "Telugu": ("te-IN", "तेलुगु"),
             "Malayalam": ("ml-IN", "मलयालम"), "Marathi": ("mr-IN", "मराठी"), "Gujarati": ("gu-IN", "गुजराती"),
             "Punjabi": ("pa-IN", "पंजाबी"), "Odia": ("od-IN", "ओड़िया")}
NAMES = {code: name for name, (code, _) in LANGUAGES.items()}
# the local word for उधार, so the translation doesn't keep the Hindi one
CREDIT = {"English": "udhaar", "Kannada": "ಉದ್ರಿ", "Tamil": "கடன்", "Bengali": "বাকি"}


def current() -> str:
    """The language code kiro replies in."""
    try:
        code = memory.preferences().get("reply_language", HINDI)
    except ValueError:  # a broken preferences file shouldn't silence kiro
        return HINDI
    return code if code in NAMES else HINDI


def choose(name: str) -> dict:
    return memory.set_preference("reply_language", LANGUAGES[name][0]) | {"language": LANGUAGES[name][1]}


def digits(text: str) -> list[str]:
    return sorted(re.findall(r"\d+", re.sub(r"(?<=\d),(?=\d)", "", text)))  # 2,500 is still 2500


async def translate(text: str, code: str) -> str:
    """Kiro's Hindi reply in the chosen language. If the translation fails or any number changes, the Hindi
    reply is spoken instead: a wrong amount is worse than the wrong language."""
    if code == HINDI:
        return text
    from agent.specialists import model  # the specialists' memory tools import this module

    name = NAMES[code]
    credit = f"उधार is credit a customer owes the shop: say {CREDIT[name]}. " if name in CREDIT else ""
    instruction = (f"Translate the shop assistant's spoken Hindi reply into everyday spoken {name}, the way people "
                   f"talk at a shop counter in India. The assistant is a woman. Keep every number as digits, and every "
                   f"name the same but written in {name} letters. {credit}Reply with the translation only.")
    try:
        translated = (await model("general").ainvoke([SystemMessage(instruction), HumanMessage(text)])).content.strip()
    except Exception:  # the reply is ready; saying it in Hindi beats saying nothing
        return text
    return translated if translated and digits(translated) == digits(text) else text
