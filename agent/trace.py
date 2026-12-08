"""Private, bounded JSONL request traces; never store microphone audio or API keys."""

import json
import logging
import os
from datetime import datetime, timezone
from functools import cache
from logging.handlers import RotatingFileHandler
from pathlib import Path

PATH = Path("data/logs/agent.jsonl")


@cache
def logger():
    PATH.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    output = logging.getLogger("kiro.agent.trace")
    output.setLevel(logging.INFO)
    output.propagate = False
    handler = RotatingFileHandler(PATH, maxBytes=2_000_000, backupCount=2, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(message)s"))
    output.addHandler(handler)
    return output


def record(conversation: str, turn: str, event: dict):
    text = json.dumps({"at": datetime.now(timezone.utc).isoformat(), "conversation": conversation,
                       "turn": turn, **event}, ensure_ascii=False)
    for name in ("SARVAM_API_KEY", "GROQ_API_KEY"):
        if os.environ.get(name):
            text = text.replace(os.environ[name], "[redacted]")
    logger().info(text)
