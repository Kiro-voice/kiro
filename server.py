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
from fastapi import Body, FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles

from agent import language, memory
from agent.graph import ranked as agent_models
from agent.reply import reply_to_turn
from store import records
from voice.config import audio_mode, settings
from voice.denoise import MODEL_PATH as GTCRN_MODEL_PATH
from voice.enrollment import MIN_SPEECH_SECONDS, RECORDING_SECONDS, enroll, forget
from voice.extract import ENROLL_MODEL_PATH, CHUNK_MODEL_PATH
from voice.pipeline import VoicePipeline
from voice.speaker import MODEL_PATH as SPEAKER_MODEL_PATH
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
    mode = audio_mode()
    if mode == "voxlock":
        paths = [ENROLL_MODEL_PATH, CHUNK_MODEL_PATH, settings["speaker_reference"]]
        if settings["speaker_verification"]:
            paths += [SPEAKER_MODEL_PATH, GTCRN_MODEL_PATH]
        for path in paths:
            if not Path(path).is_file():
                missing.append(f"owner filter file {path}")
    elif mode == "gtcrn" and not Path(GTCRN_MODEL_PATH).is_file():
        missing.append(f"model file {GTCRN_MODEL_PATH}")
    return missing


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
    missing = voice_missing()
    return {
        "noise_suppression": audio_mode(),
        "speaker_verification": settings["speaker_verification"] and audio_mode() == "voxlock",
        "voice_enrolled": Path(settings["speaker_reference"]).is_file(),
        "enrollment_seconds": RECORDING_SECONDS,
        "enrollment_min_speech_seconds": MIN_SPEECH_SECONDS,
        "stt_provider": settings["stt_provider"],
        "wake_word_mode": settings["wake_word_mode"],
        "turn_model": settings["turn_model"],
        "turn_finished_above": settings["turn_finished_above"],
        "listen_until_silence_seconds": settings["listen_until_silence_seconds"],  # None: listens until Stop
        "agent_model": (agent_models or settings["agent_models"])[0]["model"],
        "agent_models": [m["model"] for m in (agent_models or settings["agent_models"])],
        "router_model": settings["router_model"],
        "stt_model": "saaras:v4",
        "tts_model": f"{TTS_MODEL} · {TTS_SPEAKER}",
        "instant_replies_on": settings["instant_replies_on"],
        "interrupting_on": True,  # say "Kiro" or hold Space while kiro speaks
        "voice_ready": not missing,
        "voice_missing": missing,
    }


@app.post("/voice/enroll")
def enroll_voice(body: bytes = Body(media_type="application/octet-stream")):
    if not Path("models/silero_vad.onnx").is_file():
        raise HTTPException(503, "The speech-detection model is missing. Install the voice models first.")
    try:
        seconds = enroll(body)
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    except OSError as error:
        raise HTTPException(500, "Could not save your voice recording.") from error
    return {"enrolled": True, "speech_seconds": round(seconds, 2)}


@app.delete("/voice/enroll")
def delete_voice():
    """Forget the owner's voice; listening switches to GTCRN, even mid-session."""
    try:
        deleted = forget()
    except OSError as error:
        raise HTTPException(500, "Could not delete the saved voice.") from error
    return {"enrolled": False, "deleted": deleted}


@app.get("/dashboard")
def dashboard_data():
    """The shop's records and kiro's memory, for the dashboard tab."""
    try:
        notes = {"facts": memory.read("shop_profile"), "open_loops": memory.read("open_loops"), "error": None}
    except ValueError as error:  # a hand-edited memory file shouldn't hide the shop's records
        notes = {"facts": [], "open_loops": [], "error": str(error)}
    return {**records.dashboard(), "memory": {**notes, "reply_language": language.NAMES[language.current()]}}


@app.websocket("/listen")
async def listen(ws: WebSocket):
    """The browser sends 16 kHz mono 16-bit audio; we send back logs, transcripts and kiro's spoken replies.

    It also sends {"type": "talk_start"} / {"type": "talk_end"} when Space is held / released,
    {"type": "kiro_speaking", "on": ...} when kiro's reply starts / stops playing (then only "Kiro" is listened for),
    and {"type": "interrupt"} when Space is pressed while kiro speaks. An interrupt cancels the reply being made.
    """
    await ws.accept()
    missing = voice_missing()
    if missing:
        await ws.send_json({"type": "log", "at": 0, "stage": "error", "message": f"voice is off, missing: {'; '.join(missing)}"})
        await ws.close()
        return
    pipeline = VoicePipeline(capture_audio=ws.query_params.get("capture_audio") == "1")
    turns = asyncio.Queue()  # finished turns waiting for a reply
    try:
        conversation = str(uuid.UUID(ws.query_params.get("conversation", str(uuid.uuid4()))))
    except ValueError:
        await ws.close(code=1008, reason="Invalid conversation ID")
        return
    replying = {"task": None}  # the reply being made right now, so an interrupt can cancel it
    answering = asyncio.create_task(answer_turns(ws, turns, conversation, replying, pipeline))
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


async def answer_turns(ws: WebSocket, turns: asyncio.Queue, conversation: str, replying: dict, pipeline: VoicePipeline):
    """Replies to turns one at a time, in the order they were spoken. Listening carries on meanwhile.

    Each reply streams out as it's made; "reply_end" tells the page that this turn's audio is complete.
    An interrupt cancels the reply (replying["task"]); anything already saved stays saved.
    """
    async def send_reply(turn):
        async for event in reply_to_turn(turn["text"], turn["at"], conversation, turn.get("addressed", True)):
            await ws.send_json({**event, "clip_id": turn.get("clip_id")})
            if event["type"] == "ignored":  # meant for someone else: it doesn't keep the listening window open
                for window_event in pipeline.turn_ignored():
                    await ws.send_json(window_event)

    while True:
        turn = await turns.get()
        replying["task"] = asyncio.create_task(send_reply(turn))
        try:
            await replying["task"]
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling():  # the connection closed: stop answering altogether
                raise
            await ws.send_json({"type": "log", "at": turn["at"], "stage": "interrupt", "message": "reply cancelled", "clip_id": turn.get("clip_id")})
        except Exception as error:  # keep answering later turns, and show what went wrong
            await ws.send_json({"type": "log", "at": turn["at"], "stage": "error", "message": f"reply failed: {error!r}", "clip_id": turn.get("clip_id")})
        finally:
            replying["task"] = None
        await ws.send_json({"type": "reply_end", "clip_id": turn.get("clip_id")})


app.mount("/", StaticFiles(directory="web", html=True), name="web")
