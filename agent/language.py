"""The one language kiro replies in, until the owner asks for another.

The owner may speak any language; speech-to-text understands them all. Kiro answers in the language the owner chose
by voice ("अब से English में बात करो"), saved in memory (data/memory/preferences.md), and Hindi until then.
Report answers and general replies are written by the model straight in that language (agent/specialists.py).
Read-backs, confirmations and questions are built in Hindi by code, so the ledger checks stay in one language;
each is translated here just before it is spoken.
"""

import re

from langchain_core.messages import HumanMessage, SystemMessage

from agent import memory

HINDI = "hi-IN"
# Sarvam's voice languages: name -> (code, name as kiro says it in Hindi)
# (English is "अंग्रेज़ी": with the word "English" in it, the translator left the confirmation in Hindi, 6 of 6 times)
LANGUAGES = {"Hindi": ("hi-IN", "हिंदी"), "English": ("en-IN", "अंग्रेज़ी"), "Bengali": ("bn-IN", "बंगाली"),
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
    """Switches to the language the owner asked for. One kiro can't speak is refused, and the current one stays."""
    known = next((known for known in LANGUAGES if known.casefold() == name.strip().casefold()), None)
    if known is None:
        spoken = ", ".join(hindi_name for _, hindi_name in LANGUAGES.values())
        stays = LANGUAGES[NAMES[current()]][1]
        return {"status": "unsupported", "requested": name, "language": None,
                "question": f"माफ़ कीजिए, वह भाषा मैं अभी नहीं बोल सकती। मैं {spoken} में बात कर सकती हूँ। "
                            f"तब तक {stays} में ही बात करती हूँ।"}
    return memory.set_preference("reply_language", LANGUAGES[known][0]) | {"language": LANGUAGES[known][1]}


def hindi(text: str) -> bool:
    """Mostly Devanagari: e.g. the fixed Hindi refusal, or a model that wrote Hindi despite the reply language."""
    letters = [letter for letter in text if letter.isalpha()]
    return sum("\u0900" <= letter <= "\u097f" for letter in letters) * 2 > len(letters)


def digits(text: str) -> list[int]:
    """The numbers in text: 2,500 is 2500, and Bengali ১২০ is 120."""
    return sorted(int(number) for number in re.findall(r"\d+", re.sub(r"(?<=\d),(?=\d)", "", text)))


async def translate(text: str, code: str) -> str:
    """Kiro's Hindi reply in the chosen language. If the translation fails or any number changes, the Hindi
    reply is spoken instead: a wrong amount is worse than the wrong language."""
    if code == HINDI:
        return text
    from agent.specialists import model  # the specialists' memory tools import this module

    name = NAMES[code]
    # only when the reply has it: mentioning udhaar otherwise made the model add "Your udhaar is 500."
    credit = f"उधार is credit a customer owes the shop: say {CREDIT[name]}. " if name in CREDIT and "उधार" in text else ""
    instruction = (f"Translate the shop assistant's spoken Hindi reply into everyday spoken {name}, the way people "
                   f"talk at a shop counter in India. The assistant is a woman. Keep every number as digits 0-9, and "
                   f"every name the same but written in {name} letters. {credit}Translate only what is there and add "
                   f"nothing. Reply with the translation only.")
    try:
        translated = (await model("general").ainvoke([SystemMessage(instruction), HumanMessage(text)])).content.strip()
    except Exception:  # the reply is ready; saying it in Hindi beats saying nothing
        return text
    return translated if translated and digits(translated) == digits(text) else text
