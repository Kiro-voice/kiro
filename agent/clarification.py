"""Clarifications and memory acknowledgements use code, not invented ledger claims."""

import json
from typing import Literal

from langchain_core.tools import tool

QUESTIONS = {
    "payment_direction": "क्या ये पैसे ग्राहक ने पुराना उधार चुकाने के लिए दिए, या आपने नया उधार दिया?",
    "customer": "यह लेनदेन किस ग्राहक का है?",
    "amount": "कितने रुपये की एंट्री करनी है?",
    "quantity": "कितनी मात्रा की एंट्री करनी है?",
    "item": "किस सामान की एंट्री करनी है?",
    "correction": "कौन सी हाल की एंट्री बदलनी है, और सही जानकारी क्या है?",
    "memory": "दुकान की कौन सी बात याद रखनी या बदलनी है?",
    "other": "कृपया साफ़ बताइए, हिसाब लिखना है, बकाया देखना है, या कोई बात याद रखनी है?",
}
# Kiro's fixed answer to anything outside the shop: no model writes it, so it can't be talked into more
OUT_OF_SCOPE = "माफ़ कीजिए, इसमें मैं मदद नहीं कर सकती। मैं दुकान की बिक्री, स्टॉक, उधार और हिसाब में मदद करती हूँ।"


def clarification_tool(*reasons):
    """ask_clarification limited to the questions one specialist may ask (inventory never asks for a customer)."""
    @tool("ask_clarification")
    def ask_clarification(reason: Literal[reasons], question: str = "") -> str:
        """Ask the owner one short question when something needed for YOUR part is missing or ambiguous.
        Use it instead of guessing a value. payment_direction: a named person gave money and it is unclear
        whether it repays old udhaar or pays for something new.
        question: one short, natural Hindi question that names what it is about, so the owner knows which entry
        you mean, e.g. "2 बिसलेरी किसके नाम उधार लिखूँ?"."""
        return json.dumps({"status": "clarification", "question": question.strip() or QUESTIONS[reason]}, ensure_ascii=False)
    return ask_clarification


ask_clarification = clarification_tool(*QUESTIONS)


@tool
def not_my_task() -> str:
    """Call this when the current request has nothing for your specialist; another specialist handles it.
    Example: the sales specialist is asked to remember the shop's closing day."""
    return json.dumps({"status": "skipped"})


def blocked(result, subject=""):
    """What to tell the owner about a write that wasn't saved, naming it when possible."""
    reason = result.get("reason")
    if result.get("question"):
        return result["question"]
    if reason == "needs_double_check":
        return f"{result['item']} की मात्रा {result['quantity']} है। क्या यही लिखूँ?"
    if reason in ("needs_confirmation", "unknown_customer", "unknown_item"):
        name = result.get("name", subject or "यह नाम")
        return f"{name} नया नाम है। इसे नया ग्राहक या सामान मानकर जोड़ दूँ?"
    if reason == "missing_customer":
        return f"{subject} किसके नाम लिखूँ?" if subject else QUESTIONS["customer"]
    if subject:
        return f"{subject} वाली एंट्री अभी सेव नहीं हुई। इसके नाम, रकम और भुगतान एक बार फिर बताइए।"
    return "यह एंट्री अभी सेव नहीं हुई। कृपया सही नाम, रकम और लेनदेन साफ़ बताइए।"


def memory_reply(result):
    if result.get("status") in ("saved", "already_exists"):
        if result.get("language"):
            return f"ठीक है, अब से मैं {result['language']} में बात करूँगी।"
        if result.get("removed"):
            return "ठीक है, वह बात मेमोरी से हटा दी।"
        if result.get("entry", {}).get("status") == "resolved":
            return "ठीक है, वह लंबित सवाल पूरा चिन्हित कर दिया।"
        return "ठीक है, वह बात नोट कर ली है।"
    entries = result.get("shop_profile", []) + result.get("open_loops", [])
    if not entries:
        return "इस बारे में कोई नोट नहीं मिला।"
    return "मेरे नोट में लिखा है, " + "। ".join(entry["text"].rstrip("। .") for entry in entries[:3]) + "।"
