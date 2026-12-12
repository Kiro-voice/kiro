"""Short-lived dialogue and saved entry receipts, independent of microphone connections."""

import time

from voice.config import settings

conversations: dict[str, list[dict]] = {}


def recent(conversation: str, overheard: bool = False) -> list[dict]:
    """The conversation's turns from the last conversation_seconds. overheard: also the talk kiro stayed quiet for
    (meant for someone else), which only the router sees, to tell an ongoing side conversation from a new request."""
    cutoff = time.time() - settings["conversation_seconds"]
    for key in list(conversations):
        conversations[key] = [turn for turn in conversations[key] if turn["at"] >= cutoff]
        if not conversations[key]:
            del conversations[key]
    return [turn for turn in conversations.get(conversation, []) if overheard or not turn.get("overheard")]


def remember(conversation: str, text: str, reply: str, specialists: list[str], receipts: list[dict],
             pending: list[dict] | None = None, source_text: str | None = None):
    recent(conversation)
    conversations.setdefault(conversation, []).append({
        "at": time.time(), "user": text, "assistant": reply,
        "specialists": specialists, "receipts": receipts,
        "pending": pending or [], "source_text": source_text or text,
    })


def overhear(conversation: str, text: str):
    """Talk kiro stayed quiet for: kept for the router only, never as dialogue for the specialists."""
    recent(conversation)
    conversations.setdefault(conversation, []).append({"at": time.time(), "user": text, "assistant": "", "overheard": True})
