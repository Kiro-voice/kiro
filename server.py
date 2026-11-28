"""Serves the test page and runs the voice pipeline on audio streamed from the browser.

Run: uvicorn server:app --reload --reload-include config.yaml, then open http://localhost:8000
"""

import asyncio
import json
import uuid
from functools import partial

import numpy as np
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles

from agent.reply import reply_to_turn
from store import records
from voice.config import settings
from voice.pipeline import VoicePipeline
from voice.tts import MODEL as TTS_MODEL, SPEAKER as TTS_SPEAKER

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
        "agent_model": settings["agent_models"][0]["model"],
        "agent_models": [m["model"] for m in settings["agent_models"]],
        "stt_model": "saaras:v4",
        "tts_model": f"{TTS_MODEL} · {TTS_SPEAKER}",
        "instant_replies_on": settings["instant_replies_on"],
        "interrupting_on": True,  # say "Kiro" or hold Space while kiro speaks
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
    pipeline = VoicePipeline()
    turns = asyncio.Queue()  # finished turns waiting for a reply
    conversation = str(uuid.uuid4())  # one chat history per connection; Stop and Start begins a new one
    replying = {"task": None}  # the reply being made right now, so an interrupt can cancel it
    answering = asyncio.create_task(answer_turns(ws, turns, conversation, replying))
    for event in pipeline.startup_events():
        await ws.send_json(event)
    await ws.send_json(pipeline.log("startup", "interrupting kiro: on (say “Kiro” or hold Space while kiro speaks)"))
    await ws.send_json(pipeline.log("startup", f"instant replies: {'on' if settings['instant_replies_on'] else 'off'}"))
    models = " → ".join(f"{m['provider']}/{m['model']}" for m in settings["agent_models"])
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
