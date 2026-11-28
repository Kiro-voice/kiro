"""Serves the test page and runs the voice pipeline on audio streamed from the browser.

Run: uvicorn server:app --reload --reload-include config.yaml, then open http://localhost:8000
"""

import asyncio

import numpy as np
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles

from voice.config import settings
from voice.pipeline import VoicePipeline

app = FastAPI()


@app.get("/settings")
def page_settings():
    """Settings the page needs before it opens the mic."""
    return {"noise_suppression": settings["noise_suppression"]}


@app.websocket("/listen")
async def listen(ws: WebSocket):
    """The browser sends 16 kHz mono 16-bit audio; we send back log and transcript events."""
    await ws.accept()
    pipeline = VoicePipeline()
    for event in pipeline.startup_events():
        await ws.send_json(event)
    try:
        while True:
            chunk = np.frombuffer(await ws.receive_bytes(), dtype=np.int16).astype(np.float32) / 32768
            for event in await asyncio.to_thread(pipeline.feed, chunk):
                await ws.send_json(event)
    except WebSocketDisconnect:
        pass


app.mount("/", StaticFiles(directory="web", html=True), name="web")
