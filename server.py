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
from voice.config import settings
from voice.pipeline import VoicePipeline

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
        "agent_model": settings["groq_llm_model"],
        "instant_replies_on": settings["instant_replies_on"],
        "interrupting_on": False,  # not built yet: the mic is paused while kiro speaks
    }


@app.websocket("/listen")
async def listen(ws: WebSocket):
    """The browser sends 16 kHz mono 16-bit audio; we send back logs, transcripts and kiro's spoken replies.

    The browser stops sending audio while a reply is playing, so kiro never hears itself.
    It also sends {"type": "talk_start"} / {"type": "talk_end"} when Space is held / released.
    """
    await ws.accept()
    pipeline = VoicePipeline()
    turns = asyncio.Queue()  # finished turns waiting for a reply
    conversation = str(uuid.uuid4())  # one chat history per connection; Stop and Start begins a new one
    answering = asyncio.create_task(answer_turns(ws, turns, conversation))
    for event in pipeline.startup_events():
        await ws.send_json(event)
    await ws.send_json(pipeline.log("startup", "interrupting kiro: off (mic is paused while kiro speaks)"))
    await ws.send_json(pipeline.log("startup", f"instant replies: {'on' if settings['instant_replies_on'] else 'off'}"))
    try:
        while True:
            message = await ws.receive()
            if message["type"] == "websocket.disconnect":
                break
            if message.get("bytes") is not None:  # mic audio
                chunk = np.frombuffer(message["bytes"], dtype=np.int16).astype(np.float32) / 32768
                work = partial(pipeline.feed, chunk)
            else:  # talk key (holding Space on the page)
                key = json.loads(message["text"])["type"]
                work = pipeline.talk_start if key == "talk_start" else pipeline.talk_end
            for event in await asyncio.to_thread(work):
                await ws.send_json(event)
                if event["type"] == "turn":
                    await turns.put(event)
    except WebSocketDisconnect:
        pass
    finally:
        answering.cancel()


async def answer_turns(ws: WebSocket, turns: asyncio.Queue, conversation: str):
    """Replies to turns one at a time, in the order they were spoken. Listening carries on meanwhile.

    Each reply streams out as it's made; "reply_end" tells the page that this turn's audio is complete.
    """
    while True:
        turn = await turns.get()
        try:
            async for event in reply_to_turn(turn["text"], turn["at"], conversation):
                await ws.send_json(event)
        except Exception as error:  # keep answering later turns, and show what went wrong
            await ws.send_json({"type": "log", "at": turn["at"], "stage": "error", "message": f"reply failed: {error!r}"})
        await ws.send_json({"type": "reply_end"})


app.mount("/", StaticFiles(directory="web", html=True), name="web")
