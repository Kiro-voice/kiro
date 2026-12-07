"""Serves the page and runs the voice pipeline on audio streamed from the browser.

Run: uvicorn server:app --reload --reload-include config.yaml, then open http://localhost:8000
     (or with Docker: docker compose up)

Without the API keys or model files, the page and the dashboard still work; only voice is switched off,
and the page says what's missing.
"""

import asyncio
import json
import os
import uuid
from functools import partial
from pathlib import Path

import numpy as np
from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles

from agent.graph import ranked as agent_models
from agent.reply import reply_to_turn
from store import records
from voice.config import settings
from voice.denoise import MODEL_PATH as GTCRN_MODEL_PATH
from voice.tts import MODEL as TTS_MODEL, SPEAKER as TTS_SPEAKER

load_dotenv()


def voice_missing() -> list[str]:
    """What voice needs but doesn't have: API keys in .env and model files."""
    missing = []
    if not os.environ.get("SARVAM_API_KEY"):
        missing.append("SARVAM_API_KEY in .env (speech to text and kiro's voice)")
    if "groq" in (settings["stt_provider"], settings["wake_word_mode"]) and not os.environ.get("GROQ_API_KEY"):
        missing.append("GROQ_API_KEY in .env (speech to text set to Groq in config.yaml)")
    if not agent_models:
        missing.append("GROQ_API_KEY or SARVAM_API_KEY in .env (the agent's model)")
    for path in ("models/silero_vad.onnx", f"models/indic-smart-turn/indic-smart-turn-{settings['turn_model']}.onnx"):
        if not Path(path).exists():
            missing.append(f"model file {path}")
    if settings["noise_suppression"] == "gtcrn" and not Path(GTCRN_MODEL_PATH).is_file():
        missing.append(f"model file {GTCRN_MODEL_PATH}")
    return missing


VOICE_MISSING = voice_missing()
if not VOICE_MISSING:
    from voice.pipeline import VoicePipeline  # loads the silence and turn models
else:
    print("voice is off, missing:", "; ".join(VOICE_MISSING))

app = FastAPI()


@app.middleware("http")
async def always_fresh(request, call_next):
    """The browser re-checks page files on every load, so edits to web/ show up without a hard refresh."""
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-cache"
    return response


@app.get("/settings")
def page_settings():
    """Settings the page needs before it opens the mic."""
    return {
        "noise_suppression": settings["noise_suppression"],
        "stt_provider": settings["stt_provider"],
        "wake_word_mode": settings["wake_word_mode"],
        "turn_model": settings["turn_model"],
        "agent_model": (agent_models or settings["agent_models"])[0]["model"],
        "agent_models": [m["model"] for m in (agent_models or settings["agent_models"])],
        "stt_model": "saaras:v4",
        "tts_model": f"{TTS_MODEL} · {TTS_SPEAKER}",
        "instant_replies_on": settings["instant_replies_on"],
        "interrupting_on": True,  # say "Kiro" or hold Space while kiro speaks
        "voice_ready": not VOICE_MISSING,
        "voice_missing": VOICE_MISSING,
    }


@app.get("/dashboard")
def dashboard_data():
    """Today's totals, stock, today's sales and udhaar, for the dashboard tab."""
    return records.dashboard()


@app.websocket("/listen")
async def listen(ws: WebSocket):
    """The browser sends 16 kHz mono 16-bit audio; we send back logs, transcripts and kiro's spoken replies.

    It also sends {"type": "talk_start"} / {"type": "talk_end"} when Space is held / released,
    {"type": "kiro_speaking", "on": ...} when kiro's reply starts / stops playing (then only "Kiro" is listened for),
    and {"type": "interrupt"} when Space is pressed while kiro speaks. An interrupt cancels the reply being made.
    """
    await ws.accept()
    if VOICE_MISSING:
        await ws.send_json({"type": "log", "at": 0, "stage": "error", "message": f"voice is off, missing: {'; '.join(VOICE_MISSING)}"})
        await ws.close()
        return
    pipeline = VoicePipeline()
    turns = asyncio.Queue()  # finished turns waiting for a reply
    conversation = str(uuid.uuid4())  # one chat history per connection; Stop and Start begins a new one
    replying = {"task": None}  # the reply being made right now, so an interrupt can cancel it
    answering = asyncio.create_task(answer_turns(ws, turns, conversation, replying))
    for event in pipeline.startup_events():
        await ws.send_json(event)
    await ws.send_json(pipeline.log("startup", "interrupting kiro: on (say “Kiro” or hold Space while kiro speaks)"))
    await ws.send_json(pipeline.log("startup", f"instant replies: {'on' if settings['instant_replies_on'] else 'off'}"))
    models = " → ".join(f"{m['provider']}/{m['model']}" for m in agent_models)
    await ws.send_json(pipeline.log("startup", f"agent models, in order: {models}"))
    try:
        while True:
            message = await ws.receive()
            if message["type"] == "websocket.disconnect":
                break
            if message.get("bytes") is not None:  # mic audio
                chunk = np.frombuffer(message["bytes"], dtype=np.int16).astype(np.float32) / 32768
                work = partial(pipeline.feed, chunk)
            else:  # talk key, kiro speaking on / off, or Space pressed while kiro speaks
                control = json.loads(message["text"])
                work = {"talk_start": pipeline.talk_start, "talk_end": pipeline.talk_end,
                        "kiro_speaking": partial(pipeline.set_kiro_speaking, control.get("on", False)),
                        "interrupt": partial(pipeline.interrupt, "Space held")}[control["type"]]
            for event in await asyncio.to_thread(work):
                await ws.send_json(event)
                if event["type"] == "turn":
                    await turns.put(event)
                if event["type"] == "interrupt" and replying["task"]:
                    replying["task"].cancel()
    except WebSocketDisconnect:
        pass
    finally:
        answering.cancel()


async def answer_turns(ws: WebSocket, turns: asyncio.Queue, conversation: str, replying: dict):
    """Replies to turns one at a time, in the order they were spoken. Listening carries on meanwhile.

    Each reply streams out as it's made; "reply_end" tells the page that this turn's audio is complete.
    An interrupt cancels the reply (replying["task"]); anything already saved stays saved.
    """
    async def send_reply(turn):
        async for event in reply_to_turn(turn["text"], turn["at"], conversation):
            await ws.send_json(event)

    while True:
        turn = await turns.get()
        replying["task"] = asyncio.create_task(send_reply(turn))
        try:
            await replying["task"]
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling():  # the connection closed: stop answering altogether
                raise
            await ws.send_json({"type": "log", "at": turn["at"], "stage": "interrupt", "message": "reply cancelled"})
        except Exception as error:  # keep answering later turns, and show what went wrong
            await ws.send_json({"type": "log", "at": turn["at"], "stage": "error", "message": f"reply failed: {error!r}"})
        finally:
            replying["task"] = None
        await ws.send_json({"type": "reply_end"})


app.mount("/", StaticFiles(directory="web", html=True), name="web")
