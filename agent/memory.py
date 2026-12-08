"""Tool-managed records in two readable Markdown files. No arbitrary file writes."""

import json
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

from voice.config import settings

TITLES = {"shop_profile": "Shop profile", "open_loops": "Open loops"}
lock = threading.RLock()


def now():
    return datetime.now(timezone.utc).isoformat()


def read(name: str) -> list[dict]:
    title = TITLES[name]
    path = Path(settings["memory_directory"]) / f"{name}.md"
    if not path.exists():
        return []
    text = path.read_text()
    prefix = f"# {title}\n\n```json\n"
    if not text.startswith(prefix) or not text.endswith("\n```\n"):
        raise ValueError(f"Invalid memory format in {path.name}; file left unchanged")
    entries = json.loads(text[len(prefix):-len("\n```\n")])
    required = {"id", "subject", "text", "created_at"}
    if not isinstance(entries, list) or any(not isinstance(entry, dict) or not required <= entry.keys()
            or any(not isinstance(entry[key], str) for key in required)
            or (name == "open_loops" and entry.get("status") not in ("open", "resolved")) for entry in entries):
        raise ValueError(f"Invalid entries in {path.name}; file left unchanged")
    return entries


def write(name: str, entries: list[dict]):
    path = Path(settings["memory_directory"]) / f"{name}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    text = f"# {TITLES[name]}\n\n```json\n{json.dumps(entries, ensure_ascii=False, indent=2)}\n```\n"
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as output:
            temporary = Path(output.name)
            output.write(text)
        temporary.replace(path)
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)


def search(query: str = "", include_resolved: bool = False) -> dict:
    words = query.casefold().split()
    with lock:
        result = {}
        for name in TITLES:
            entries = read(name)
            if name == "open_loops" and not include_resolved:
                entries = [entry for entry in entries if entry["status"] == "open"]
            matches = [entry for entry in entries if not words or any(
                word in f"{entry['subject']} {entry['text']}".casefold() for word in words)]
            # A name/topic may arrive in another script. Return available notes
            # for the memory specialist to inspect when lexical matching fails.
            result[name] = matches or entries
        return {"status": "ok", **result}


def add(name: str, subject: str, text: str) -> dict:
    subject, text = subject.strip(), text.strip()
    if not subject or not text or len(subject) > 120 or len(text) > 2000:
        return {"status": "not_saved", "reason": "Provide a subject (1–120 characters) and text (1–2000)."}
    with lock:
        entries = read(name)
        for entry in entries:
            if entry["subject"].casefold() == subject.casefold() and entry["text"].casefold() == text.casefold() \
                    and (name != "open_loops" or entry["status"] == "open"):
                return {"status": "already_exists", "entry": entry}
        entry = {"id": f"{'fact' if name == 'shop_profile' else 'loop'}-{uuid.uuid4().hex[:12]}",
                 "subject": subject, "text": text, "created_at": now()}
        if name == "open_loops":
            entry["status"] = "open"
        entries.append(entry)
        write(name, entries)
        return {"status": "saved", "type": "memory", "entry": entry}


def update(name: str, entry_id: str, text: str) -> dict:
    if not text.strip() or len(text) > 2000:
        return {"status": "not_saved", "reason": "Provide text between 1 and 2000 characters."}
    with lock:
        entries = read(name)
        entry = next((entry for entry in entries if entry["id"] == entry_id), None)
        if entry is None:
            return {"status": "not_saved", "reason": "Unknown memory ID; search memory first."}
        if name == "shop_profile":
            entry["text"] = text.strip()
        else:
            entry.update(status="resolved", resolution=text.strip())
        entry["updated_at"] = now()
        write(name, entries)
        return {"status": "saved", "type": "memory", "entry": entry}


def forget(entry_id: str) -> dict:
    with lock:
        entries = read("shop_profile")
        kept = [entry for entry in entries if entry["id"] != entry_id]
        if len(kept) == len(entries):
            return {"status": "not_saved", "reason": "Unknown fact ID; search memory first."}
        write("shop_profile", kept)
        return {"status": "saved", "type": "memory", "removed": entry_id}
