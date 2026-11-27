"""Kiro HTTP API (contract: ../../docs/API.md)."""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from .config import settings
from .db.seed import seed
from .db.store import Ledger, day_start
from .dialogue.manager import Kiro, TurnMeta
from .i18n import LANGUAGES
from .security import MAX_TEXT_CHARS, bearer, check_token, rate_limit
from .speech.audio import AudioError, inspect_wav
from .speech.stt import WisprSTT
from .speech.tts import SarvamTTS

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("kiro")


class Broadcaster:
    """Pushes a fresh snapshot to every SSE subscriber after each ledger write."""

    def __init__(self) -> None:
        self.queues: set[asyncio.Queue] = set()
        self.loop: asyncio.AbstractEventLoop | None = None

    def notify(self, _shop_id: str) -> None:
        if self.loop is None:
            return
        for q in list(self.queues):
            self.loop.call_soon_threadsafe(_put_latest, q)


def _put_latest(q: asyncio.Queue) -> None:
    if q.empty():
        q.put_nowait("changed")


ledger = Ledger(settings.database_url)
broadcaster = Broadcaster()
kiro: Kiro | None = None
tts = SarvamTTS()


def get_kiro() -> Kiro:
    assert kiro is not None
    return kiro


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global kiro
    seed(ledger, settings.shop_id)
    kiro = Kiro(ledger, settings.shop_id, stt=WisprSTT())
    broadcaster.loop = asyncio.get_running_loop()
    ledger.listeners.append(broadcaster.notify)
    log.info("Kiro ready · shop=%s · stt=%s · tts=%s · llm=%s", settings.shop_id,
             "wispr" if kiro.stt.enabled else "browser", "sarvam" if tts.enabled else "browser", kiro.llm.available)
    yield


app = FastAPI(title="Kiro", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["GET", "POST", "PUT"],
    allow_headers=["Authorization", "Content-Type"],
)
auth = [Depends(bearer), Depends(rate_limit)]


class _Body(BaseModel):
    model_config = ConfigDict(extra="ignore")


class Meta(_Body):
    mode: Literal["command", "counter"] = "command"
    trigger: Literal["wake", "tap", "hold", "followup", "counter", "typed", "offline"] = "tap"
    speaker: Literal["shopkeeper", "other", "unknown"] = "unknown"
    speaker_score: float | None = Field(default=None, ge=-1, le=1)
    noise_db: float | None = Field(default=None, ge=-140, le=20)
    snr_db: float | None = Field(default=None, ge=-60, le=120)
    duration_ms: float = Field(default=0, ge=0, le=120000)
    speech_ms: float = Field(default=0, ge=0, le=120000)
    captured_at: str | None = None
    offline_queued: bool = False
    client_turn_id: str | None = Field(default=None, max_length=80)


class TextTurn(Meta):
    text: str = Field(max_length=MAX_TEXT_CHARS)


class ShopUpdate(_Body):
    language: Literal["hinglish", "hindi", "english", "tamil", "bengali"] | None = None
    name: str | None = Field(default=None, max_length=80)


class ModeBody(_Body):
    mode: Literal["command", "counter"]


class AnswerBody(_Body):
    option_id: str = Field(max_length=80)


class ManualBody(_Body):
    action: Literal["sale", "stock_in", "payment"]
    product_id: str | None = Field(default=None, max_length=64)
    qty: float | None = Field(default=None, gt=0, le=10000)
    unit_price: float | None = Field(default=None, ge=0, le=100000)
    amount: float | None = Field(default=None, gt=0, le=200000)
    customer_id: str | None = Field(default=None, max_length=64)
    payment_mode: Literal["cash", "upi", "udhaar"] | None = None


class TTSBody(_Body):
    text: str = Field(max_length=300)
    language: Literal["hinglish", "hindi", "english", "tamil", "bengali"] | None = None


def _meta(m: Meta) -> TurnMeta:
    return TurnMeta(mode=m.mode, trigger=m.trigger, speaker=m.speaker, speaker_score=m.speaker_score, noise_db=m.noise_db,
                    snr_db=m.snr_db, duration_ms=m.duration_ms, speech_ms=m.speech_ms, offline_queued=m.offline_queued,
                    client_turn_id=m.client_turn_id)


# ------------------------------------------------------------------ routes
@app.get("/api/health")
def health() -> dict:
    return {"ok": True}


@app.get("/api/config", dependencies=auth)
def config() -> dict:
    k = get_kiro()
    shop = ledger.shop(settings.shop_id)
    return {
        "shop": {"id": shop["id"], "name": shop["name"], "language": shop["language"]},
        "stt_provider": "wispr" if k.stt and k.stt.enabled else "browser",
        "tts_provider": "sarvam" if tts.enabled else "browser",
        "llm": k.llm.available,
        "languages": LANGUAGES,
        "vad": {"preroll_ms": settings.preroll_ms, "end_pause_ms": settings.end_pause_ms,
                "max_wait_ms": settings.max_wait_ms, "barge_in_ms": settings.barge_in_ms},
    }


@app.put("/api/shop", dependencies=auth)
def update_shop(body: ShopUpdate) -> dict:
    ledger.update_shop(settings.shop_id, language=body.language, name=body.name)
    return get_kiro().snapshot()


@app.get("/api/state", dependencies=auth)
def state() -> dict:
    return get_kiro().snapshot()


@app.get("/api/products", dependencies=auth)
def products() -> list[dict]:
    stock = ledger.stock_map(settings.shop_id)
    return [
        {"id": p["id"], "name": p["name"], "aliases": p["aliases"], "unit": p["unit"], "price": p["price"],
         "stock": round(stock.get(p["id"], 0.0), 3), "low_stock_threshold": p["low_stock_threshold"]}
        for p in ledger.products(settings.shop_id)
    ]


@app.get("/api/customers", dependencies=auth)
def customers() -> list[dict]:
    bal = ledger.balances(settings.shop_id)
    return [
        {"id": c["id"], "name": c["name"], "aliases": c["aliases"], "phone": c["phone"], "balance": round(bal.get(c["id"], 0.0), 2)}
        for c in ledger.customers(settings.shop_id)
    ]


@app.get("/api/entries", dependencies=auth)
def entries(type: Literal["sale", "stock_in", "payment", "opening", "void"] | None = None, days: int = Query(1, ge=1, le=90)) -> list[dict]:
    k = get_kiro()
    rows = ledger.entries(settings.shop_id, since=day_start(days - 1), types=[type] if type else None, include_inactive=True)
    return [k._entry_json(e) for e in rows]


@app.get("/api/restock", dependencies=auth)
def restock() -> list[dict]:
    return get_kiro().bus.call("restock", "low_stock")


@app.get("/api/summary", dependencies=auth)
def summary() -> dict:
    return get_kiro().summary()


@app.post("/api/turn/audio", dependencies=auth)
async def turn_audio(audio: UploadFile = File(...), meta: str = Form("{}")) -> dict:
    try:
        m = Meta.model_validate(json.loads(meta or "{}"))
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, "bad meta") from exc
    data = await audio.read(2_000_001)
    try:
        info = inspect_wav(data)
    except AudioError as exc:
        raise HTTPException(422, str(exc)) from exc
    tm = _meta(m)
    tm.duration_ms = tm.duration_ms or info["duration_ms"]
    # audio stays in memory for transcription only; it is never written anywhere
    return await asyncio.to_thread(get_kiro().handle_audio, data, tm)


@app.post("/api/turn/text", dependencies=auth)
def turn_text(body: TextTurn) -> dict:
    return get_kiro().handle_text(body.text, _meta(body))


@app.post("/api/turn/flush", dependencies=auth)
def turn_flush() -> dict:
    return get_kiro().flush()


@app.post("/api/card/{card_id}/confirm", dependencies=auth)
def card_confirm(card_id: str) -> dict:
    return get_kiro().confirm_card(card_id)


@app.post("/api/card/{card_id}/cancel", dependencies=auth)
def card_cancel(card_id: str) -> dict:
    return get_kiro().cancel_card(card_id)


@app.post("/api/card/{card_id}/timeout", dependencies=auth)
def card_timeout(card_id: str) -> dict:
    return get_kiro().timeout_card(card_id)


@app.post("/api/question/answer", dependencies=auth)
def question_answer(body: AnswerBody) -> dict:
    return get_kiro().answer_question(body.option_id)


@app.post("/api/question/timeout", dependencies=auth)
def question_timeout() -> dict:
    return get_kiro().question_timeout()


@app.post("/api/check/{check_id}/approve", dependencies=auth)
def check_approve(check_id: str) -> dict:
    return get_kiro().approve_check(check_id)


@app.post("/api/check/{check_id}/dismiss", dependencies=auth)
def check_dismiss(check_id: str) -> dict:
    return get_kiro().dismiss_check(check_id)


@app.post("/api/entries/{entry_id}/undo", dependencies=auth)
def entry_undo(entry_id: str) -> dict:
    return get_kiro().undo(entry_id)


@app.post("/api/mode", dependencies=auth)
def set_mode(body: ModeBody) -> dict:
    return get_kiro().set_mode(body.mode)


@app.post("/api/manual", dependencies=auth)
def manual(body: ManualBody) -> dict:
    return get_kiro().manual(body.model_dump())


@app.post("/api/tts", dependencies=auth)
def speak(body: TTSBody) -> Response:
    lang = body.language or ledger.shop(settings.shop_id)["language"]
    audio = tts.synth(body.text, lang)
    if not audio:
        return Response(status_code=204)
    return Response(content=audio, media_type="audio/wav")


@app.get("/api/events")
async def events(request: Request, token: str = Query("")) -> StreamingResponse:
    check_token(token)
    q: asyncio.Queue = asyncio.Queue(maxsize=1)
    broadcaster.queues.add(q)

    async def stream():
        try:
            snap = await asyncio.to_thread(get_kiro().snapshot)
            yield f"event: state\ndata: {json.dumps(snap)}\n\n"
            while not await request.is_disconnected():
                try:
                    await asyncio.wait_for(q.get(), timeout=15)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
                    continue
                await asyncio.sleep(0.05)  # coalesce bursts of writes
                snap = await asyncio.to_thread(get_kiro().snapshot)
                yield f"event: state\ndata: {json.dumps(snap)}\n\n"
        finally:
            broadcaster.queues.discard(q)

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def run() -> None:
    import uvicorn

    uvicorn.run("kiro.main:app", host="0.0.0.0", port=8000, reload=False)
