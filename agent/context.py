"""Short-lived dialogue and saved entry receipts, independent of microphone connections."""

import time

from voice.config import settings

conversations: dict[str, list[dict]] = {}


def recent(conversation: str) -> list[dict]:
    cutoff = time.time() - settings["conversation_seconds"]
    for key in list(conversations):
        conversations[key] = [turn for turn in conversations[key] if turn["at"] >= cutoff]
        if not conversations[key]:
            del conversations[key]
    return conversations.get(conversation, []).copy()


def remember(conversation: str, text: str, reply: str, specialists: list[str], receipts: list[dict],
             pending: list[dict] | None = None, source_text: str | None = None):
    recent(conversation)
    conversations.setdefault(conversation, []).append({
        "at": time.time(), "user": text, "assistant": reply,
        "specialists": specialists, "receipts": receipts,
        "pending": pending or [], "source_text": source_text or text,
    })
