"""Dialogue manager: one shop, one session. Every turn flows through here.

    transcript → quality gate → end-of-turn check → wake word / speaker gate
      → Counter mode tracker  (Counter mode)
      → pending card?  yes / no / edit         (read-back)
      → LangGraph (Jev → specialist)           (new turn or answer to a question)
      → cards / question / answer / saved → reply under 12 words

Kiro never saves when unsure: cards wait for "haan" (or 4 s of silence on low-risk cards),
risky ones need an explicit "haan", unanswered questions go to the "Check karo" tray.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from ..agents.actions import PAY_VERBS, SALE_VERBS, STOCK_VERBS, process_drafts
from ..agents.common import AgentResult, Draft, DraftLine, TurnContext, build_card, cards_result, commit, entry_label
from ..agents.correction import undo_entry
from ..agents.fill import next_gap
from ..agents.graph import KiroGraph
from ..agents.jev import Jev
from ..agents.llm import LLMRouter
from ..agents.summary import briefing
from ..config import settings
from ..db.store import Ledger, LedgerError, day_start, time_label
from ..i18n import fmt_num, t
from ..nlu.matcher import Candidate
from ..nlu.normalizer import Normalized, normalize, yes_no
from ..nlu.parser import STOPWORDS, Parsed, candidates_from, parse
from ..nlu.quality import assess
from ..nlu.turn import is_complete
from ..tools.bus import ToolBus, ToolFailed
from .counter import CounterTracker

log = logging.getLogger("kiro.dialogue")

COMMAND_TRIGGERS = {"tap", "hold", "typed", "followup", "wake", "offline"}


@dataclass
class TurnMeta:
    mode: str = "command"
    trigger: str = "tap"
    speaker: str = "unknown"
    speaker_score: float | None = None
    noise_db: float | None = None
    snr_db: float | None = None
    duration_ms: float = 0
    speech_ms: float = 0
    offline_queued: bool = False
    final: bool = False
    client_turn_id: str | None = None

    @staticmethod
    def from_dict(d: dict | None) -> "TurnMeta":
        d = d or {}
        known = {k: d[k] for k in TurnMeta.__dataclass_fields__ if k in d and d[k] is not None}
        return TurnMeta(**known)


@dataclass
class Session:
    mode: str = "command"
    counter_paused: bool = False
    pending_cards: list[dict] = field(default_factory=list)
    pending_question: dict | None = None
    held_text: str | None = None
    held_at: float = 0.0
    fail_streak: int = 0
    noisy_streak: int = 0
    last_spoken: str | None = None
    awaiting_command_until: float = 0.0
    recent: deque = field(default_factory=lambda: deque(maxlen=6))
    counter: CounterTracker = field(default_factory=CounterTracker)


class Kiro:
    def __init__(self, ledger: Ledger, shop_id: str, stt: Any = None):
        self.ledger = ledger
        self.shop_id = shop_id
        self.bus = ToolBus(ledger, shop_id)
        self.session = Session()
        self.stt = stt
        self.llm = LLMRouter()
        self._lock = threading.RLock()
        self._retrain()

    # ------------------------------------------------------------- plumbing
    def _retrain(self) -> None:
        self._products = candidates_from(self.ledger.products(self.shop_id))
        self._customers = candidates_from(self.ledger.customers(self.shop_id))
        self.jev = Jev(self._products, self._customers)
        self.graph = KiroGraph(self.jev, self.llm)
        self._catalogue_version = (len(self._products), len(self._customers))

    def _candidates(self) -> tuple[list[Candidate], list[Candidate]]:
        prods = self.ledger.products(self.shop_id)
        custs = self.ledger.customers(self.shop_id)
        if (len(prods), len(custs)) != self._catalogue_version:
            self._products, self._customers = candidates_from(prods), candidates_from(custs)
            self._catalogue_version = (len(prods), len(custs))
        return self._products, self._customers

    @property
    def lang(self) -> str:
        return self.ledger.shop(self.shop_id)["language"]

    def ctx(self, source: str = "command", utterance_id: str | None = None, transcript: str = "") -> TurnContext:
        return TurnContext(self.ledger, self.bus, self.shop_id, self.lang, self.session.mode, source, utterance_id, transcript)

    def dictionary(self) -> list[str]:
        words = ["Kiro"]
        for row in self.ledger.products(self.shop_id) + self.ledger.customers(self.shop_id):
            words.append(row["name"])
            words.extend(a for a in (row.get("aliases") or []) if a.isascii())
        return list(dict.fromkeys(words))

    def _parse(self, norm: Normalized) -> Parsed:
        prods, custs = self._candidates()
        return parse(norm, prods, custs)

    # ---------------------------------------------------------------- audio
    def handle_audio(self, wav: bytes, meta: TurnMeta) -> dict:
        if self.stt is None or not getattr(self.stt, "enabled", False):
            return self._response(AgentResult("ignored"), "", None, 0.0, None, fallback="none")
        from ..speech.stt import STTError

        try:
            text, _latency = self.stt.transcribe(wav, self.lang, self.dictionary(), list(self.session.recent))
        except STTError as exc:
            log.warning("stt failed: %s", exc)
            return self._response(AgentResult("error", None, sound="error"), "", None, 0.0, None)
        return self.handle_text(text, meta)

    # ----------------------------------------------------------------- text
    def handle_text(self, text: str, meta: TurnMeta) -> dict:
        with self._lock:
            return self._handle_text(text, meta)

    def flush(self) -> dict:
        with self._lock:
            if not self.session.held_text:
                return self._response(AgentResult("ignored"), "", None, 0.0, None)
            meta = TurnMeta(mode=self.session.mode, trigger="followup", speaker="shopkeeper", final=True)
            return self._handle_text("", meta)

    def _handle_text(self, text: str, meta: TurnMeta) -> dict:
        s = self.session
        lang = self.lang
        offline = meta.offline_queued or meta.trigger == "offline"
        text = (text or "").strip()[:500]

        # join a held, unfinished turn ("do Parle-G aur…" + "teen Maggi")
        if s.held_text and time.time() - s.held_at < 6:
            text = f"{s.held_text} {text}".strip()
        s.held_text = None

        norm = normalize(text)
        parsed = self._parse(norm)
        expecting = bool(s.pending_question or s.pending_cards)
        q = assess(
            text, norm, speech_ms=meta.speech_ms, snr_db=meta.snr_db, noise_db=meta.noise_db,
            last_spoken=s.last_spoken, expecting_answer=expecting, vocab_hit_rate=_vocab_hit_rate(parsed),
        )
        counter_turn = s.mode == "counter" and meta.trigger == "counter" and not norm.had_wake_word

        if q.outcome in {"silence", "filler", "echo"}:
            return self._response(AgentResult("ignored"), text, norm, q.confidence, None)
        if q.outcome == "no_words":
            if counter_turn:
                return self._response(AgentResult("ignored"), text, norm, 0.0, None)
            return self._failure(text, norm, q.noisy)

        # end of turn: wait (up to 2 s, client side) when the sentence is clearly unfinished
        if not meta.final and not offline and not is_complete(norm, expecting_answer=expecting):
            s.held_text, s.held_at = text, time.time()
            return self._response(AgentResult("incomplete"), text, norm, q.confidence, None)

        # Command mode gates: wake word for always-listening, enrolled voice only
        if not counter_turn and not offline:
            if s.mode == "counter" and meta.trigger == "counter" and norm.had_wake_word:
                pass  # "Kiro, sun mat" while in counter mode
            elif meta.trigger == "wake" and not expecting and not norm.had_wake_word and time.time() > s.awaiting_command_until:
                return self._response(AgentResult("ignored"), text, norm, q.confidence, None)
            if meta.speaker == "other" and meta.trigger in {"wake", "followup", "counter"}:
                return self._response(AgentResult("ignored"), text, norm, q.confidence, None)
            if norm.had_wake_word and not norm.tokens:
                s.awaiting_command_until = time.time() + 8
                return self._response(AgentResult("answer", None, sound="beep"), text, norm, q.confidence, None)

        utterance_id = self.ledger.log_utterance(
            self.shop_id, mode=s.mode, trigger=meta.trigger, speaker=meta.speaker, transcript=text,
            normalized=norm.text, confidence=q.confidence,
        )
        if text:
            s.recent.append(text)
        source = "offline" if offline else ("counter" if counter_turn else "command")
        ctx = self.ctx(source, utterance_id, text)

        if counter_turn:
            result, intent = self._counter_turn(parsed, meta, q.confidence, ctx)
        else:
            result, intent = self._command_turn(parsed, meta, ctx, offline, q.confidence)

        self.ledger.set_utterance_outcome(utterance_id, intent, result.status)
        return self._finish(result, text, norm, q.confidence, intent, q.noisy, counter_turn, offline)

    # ------------------------------------------------------- command flow
    def _command_turn(self, p: Parsed, meta: TurnMeta, ctx: TurnContext, offline: bool, conf: float) -> tuple[AgentResult, str | None]:
        s = self.session
        if offline:
            # stale audio: no pending context, nothing auto-saves, nothing is spoken
            st = self.graph.run(ctx, p, None)
            res = st["result"]
            if res.status == "needs_confirmation":
                for c in res.cards:
                    self.ledger.add_check(self.shop_id, ctx.transcript, "Offline entry", c)
                return AgentResult("needs_confirmation", None, sound=None), st.get("intent")
            if res.status == "question" and res.pending:
                self.ledger.add_check(self.shop_id, ctx.transcript, "Offline: " + res.pending["question"]["prompt"], _pending_card(res.pending, ctx))
                return AgentResult("question", None), st.get("intent")
            if res.status == "saved":  # corrections / undo from the queue still apply
                return AgentResult("saved", None, sound="chime"), st.get("intent")
            return AgentResult(res.status, None), st.get("intent")

        if s.pending_cards:
            handled = self._card_reply(p, ctx)
            if handled is not None:
                return handled, "confirm"

        st = self.graph.run(ctx, p, s.pending_question)
        res: AgentResult = st["result"]
        intent = st.get("intent")
        if st.get("abandoned"):
            self.ledger.add_check(self.shop_id, ctx.transcript, "Jawab nahi mila", _pending_card(st["abandoned"], ctx))
            s.pending_question = None
        if intent == "counter_off" and res.status == "answer":
            s.counter_paused = True
        if intent == "counter_on" and res.status == "answer":
            s.counter_paused = False
        return self._apply_result(res, ctx), intent

    def _apply_result(self, res: AgentResult, ctx: TurnContext) -> AgentResult:
        s = self.session
        if res.status == "question":
            s.pending_question = res.pending
            s.pending_cards = []
        elif res.status == "needs_confirmation":
            s.pending_question = None
            s.pending_cards = res.cards
        elif res.status == "not_understood" and res.pending is not None:
            s.pending_question = res.pending  # re-ask the same question
        elif res.status in {"saved", "cancelled", "answer"}:
            s.pending_question = None
        return res

    def _card_reply(self, p: Parsed, ctx: TurnContext) -> AgentResult | None:
        """While a card is being read back: haan saves, nahi cancels, a correction edits."""
        s = self.session
        yn = yes_no(p.norm)
        if yn == "yes":
            return self._commit_cards(s.pending_cards, ctx)
        words = [tk.norm for tk in p.norm.tokens if tk.kind != "punct"]
        has_edit = bool(p.items or p.norm.numbers or p.customer is not None or p.payment_mode)
        if yn == "no" and not has_edit:
            s.pending_cards = []
            return AgentResult("cancelled", t(ctx.lang, "cancelled"))
        if has_edit and (yn == "no" or (words and words[0] in {"galat", "actually", "matlab", "nahi", "nahin"}) or self._looks_like_edit(p)):
            return self._edit_cards(p, ctx)
        # a new, different command: low-risk cards count as accepted (like the silent countdown)
        jr = self.jev.classify(p)
        if jr.confidence >= 0.8 and jr.intent not in {"other", "refusal"}:
            cards = s.pending_cards
            if any(c["requires_explicit"] for c in cards):
                for c in cards:
                    self.ledger.add_check(self.shop_id, ctx.transcript, "Haan nahi mila", c)
            else:
                self._commit_cards(cards, ctx)
            s.pending_cards = []
            return None
        if jr.intent == "refusal":
            s.pending_cards = []
            return AgentResult("cancelled", t(ctx.lang, "cancelled"))
        return AgentResult("not_understood", t(ctx.lang, "not_understood"), cards=s.pending_cards)

    @staticmethod
    def _looks_like_edit(p: Parsed) -> bool:
        """Short phrases with a value and no action verb: "pandrah", "nahi Maggi", "Gupta aunty"."""
        words = {tk.norm for tk in p.norm.tokens}
        if words & (STOCK_VERBS | SALE_VERBS | PAY_VERBS):
            return False  # "teen Maggi becha" is a new command, not an edit
        content = [tk for tk in p.norm.tokens if tk.kind == "word" and tk.norm not in STOPWORDS]
        return len(p.norm.tokens) <= 4 and len(content) <= 2

    def _edit_cards(self, p: Parsed, ctx: TurnContext) -> AgentResult:
        s = self.session
        drafts = [Draft.from_dict(c["_draft"]) for c in s.pending_cards]
        target = drafts[0]
        mentioned = {it.product_id for it in p.items if it.product_id}
        for d in drafts:
            if any(l.product_id in mentioned for l in d.lines):
                target = d
                break
        loose = [tk for tk in p.norm.numbers]
        if target.action == "payment":
            if loose:
                target.amount, target.amount_confusable = loose[0].value, loose[0].confusable
        else:
            for it in p.items:
                line = next((l for l in target.lines if l.product_id and l.product_id == it.product_id), None)
                if line is None and len(target.lines) == 1 and it.product_id:
                    # "Maggi nahi, Parle-G": swap the product, keep the quantity
                    prod = ctx.product(it.product_id)
                    line = target.lines[0]
                    line.product_id, line.name, line.unit = prod["id"], prod["name"], prod["unit"]
                    line.is_new, line.options = False, []
                    if target.action == "sale":
                        line.unit_price = float(prod["price"]) if prod.get("price") is not None else None
                if line is None:
                    continue
                if it.qty is not None:
                    line.qty, line.qty_confusable = it.qty, it.qty_confusable
                if it.price is not None:
                    if it.price_kind == "unit":
                        line.unit_price = it.price
                    else:
                        line.unit_price = round(it.price / (line.qty or 1), 2)
                    line.price_confusable = it.price_confusable
            if not p.items:
                money = p.amounts
                if money and target.lines:
                    l = target.lines[0]
                    l.unit_price = round(money[0][0] / (l.qty or 1), 2)
                    l.price_confusable = money[0][1]
                elif p.loose_numbers and target.lines:
                    l = target.lines[0] if len(target.lines) == 1 else target.lines[-1]
                    l.qty, l.qty_confusable = p.loose_numbers[0]
        if p.customer is not None and p.customer.status == "selected" and p.customer.best:
            target.customer_id, target.customer_name = p.customer.best.id, p.customer.best.name
            if target.action == "sale" and not p.payment_mode:
                target.payment_mode = "udhaar"
        if p.payment_mode and target.action == "sale":
            target.payment_mode = p.payment_mode
        target.oversell_ok = False
        s.pending_cards = []
        res = process_drafts(drafts, ctx)
        return self._apply_result(res, ctx)

    def _commit_cards(self, cards: list[dict], ctx: TurnContext) -> AgentResult:
        s = self.session
        drafts = [Draft.from_dict(c["_draft"]) for c in cards]
        s.pending_cards = []
        try:
            res = commit(drafts, ctx)
        except (ToolFailed, LedgerError) as exc:
            log.warning("commit failed: %s", exc)
            for c in cards:
                self.ledger.add_check(self.shop_id, ctx.transcript or "", f"Save nahi hua: {exc}"[:200], c)
            return AgentResult("error", t(ctx.lang, "to_tray"), sound="error")
        return res

    # -------------------------------------------------------- counter flow
    def _counter_turn(self, p: Parsed, meta: TurnMeta, conf: float, ctx: TurnContext) -> tuple[AgentResult, str | None]:
        s = self.session
        if s.counter_paused:
            return AgentResult("ignored"), None
        decision = s.counter.observe(p, meta.speaker, conf, ctx)
        if decision.action == "save" and decision.draft is not None:
            try:
                res = commit([decision.draft], ctx)
            except (ToolFailed, LedgerError) as exc:
                card = build_card(decision.draft, ctx)
                self.ledger.add_check(self.shop_id, ctx.transcript, f"Counter: {exc}"[:200], card)
                return AgentResult("needs_confirmation", None), "sale"
            res.speak = None  # never speak over a customer: chime only
            return res, "sale"
        if decision.action == "tray" and decision.draft is not None:
            card = build_card(decision.draft, ctx)
            self.ledger.add_check(self.shop_id, ctx.transcript, decision.reason, card)
            summary = ", ".join(f"{fmt_num(l.qty)} {l.name}" for l in decision.draft.lines[:2])
            return AgentResult("needs_confirmation", t(ctx.lang, "tray_read", text=summary)), "sale"
        return AgentResult("ignored"), None

    # --------------------------------------------------------- failures
    def _failure(self, text: str, norm: Normalized | None, noisy: bool) -> dict:
        s = self.session
        s.fail_streak += 1
        s.noisy_streak = s.noisy_streak + 1 if noisy else 0
        lang = self.lang
        if s.noisy_streak >= 2 and s.fail_streak < 3:
            return self._response(AgentResult("not_understood", t(lang, "noisy"), sound="error"), text, norm, 0.0, None, fallback="hold_to_talk")
        if s.fail_streak >= 2:
            return self._response(AgentResult("not_understood", t(lang, "keypad"), sound="error"), text, norm, 0.0, None, fallback="keypad")
        return self._response(AgentResult("not_understood", t(lang, "not_understood")), text, norm, 0.0, None)

    def _finish(self, res: AgentResult, text: str, norm: Normalized, conf: float, intent: str | None,
                noisy: bool, counter_turn: bool, offline: bool) -> dict:
        s = self.session
        if res.status == "not_understood" and not counter_turn and not offline and res.question is None:
            return self._failure(text, norm, noisy)
        if res.status not in {"ignored", "incomplete"}:
            s.fail_streak = 0
            s.noisy_streak = 0
        return self._response(res, text, norm, conf, intent, speak_when_quiet=counter_turn and res.speak is not None)

    # ------------------------------------------------------ card actions
    def _find_group(self, card_id: str) -> list[dict]:
        s = self.session
        card = next((c for c in s.pending_cards if c["id"] == card_id), None)
        if card is None:
            return []
        gid = card.get("group_id") or card["id"]
        return [c for c in s.pending_cards if (c.get("group_id") or c["id"]) == gid]

    def confirm_card(self, card_id: str) -> dict:
        with self._lock:
            group = self._find_group(card_id)
            if not group:
                return self._response(AgentResult("ignored"), "", None, 1.0, None)
            res = self._commit_cards(group, self.ctx())
            return self._response(res, "", None, 1.0, "confirm")

    def cancel_card(self, card_id: str) -> dict:
        with self._lock:
            group = self._find_group(card_id)
            ids = {c["id"] for c in group}
            self.session.pending_cards = [c for c in self.session.pending_cards if c["id"] not in ids]
            return self._response(AgentResult("cancelled", t(self.lang, "cancelled") if group else None), "", None, 1.0, "cancel")

    def timeout_card(self, card_id: str) -> dict:
        """4 s of silence after the read-back saves low-risk cards. Risky ones never auto-save."""
        with self._lock:
            group = self._find_group(card_id)
            if not group or any(c["requires_explicit"] for c in group):
                return self._response(AgentResult("ignored"), "", None, 1.0, None)
            res = self._commit_cards(group, self.ctx())
            return self._response(res, "", None, 1.0, "confirm")

    def answer_question(self, option_id: str) -> dict:
        with self._lock:
            s = self.session
            if not s.pending_question:
                return self._response(AgentResult("ignored"), "", None, 1.0, None)
            ctx = self.ctx()
            st = self.graph.run(ctx, self._parse(normalize("")), s.pending_question, answer_option=option_id)
            res = self._apply_result(st["result"], ctx)
            return self._response(res, "", None, 1.0, "answer")

    def question_timeout(self) -> dict:
        with self._lock:
            s = self.session
            if not s.pending_question:
                return self._response(AgentResult("ignored"), "", None, 1.0, None)
            pending, s.pending_question = s.pending_question, None
            ctx = self.ctx()
            self.ledger.add_check(self.shop_id, pending.get("draft", {}).get("transcript", "") if pending.get("draft") else "",
                                  "Jawab nahi mila: " + pending["question"]["prompt"], _pending_card(pending, ctx))
            return self._response(AgentResult("cancelled", t(self.lang, "to_tray")), "", None, 1.0, None)

    # -------------------------------------------------------- check tray
    def approve_check(self, check_id: str) -> dict:
        with self._lock:
            row = self.ledger.check(self.shop_id, check_id)
            if not row or row["status"] != "open":
                return self._response(AgentResult("ignored"), "", None, 1.0, None)
            self.ledger.resolve_check(self.shop_id, check_id, "approved")
            card = row.get("card")
            if not card or not card.get("_draft"):
                return self._response(AgentResult("ignored"), "", None, 1.0, None)
            ctx = self.ctx()
            d = Draft.from_dict(card["_draft"])
            if d.source == "offline":
                d.source = "command"
            res = process_drafts([d], ctx)
            if res.status == "needs_confirmation":
                res = self._commit_cards(res.cards, ctx)  # approving is the explicit "haan"
            else:
                res = self._apply_result(res, ctx)
            return self._response(res, "", None, 1.0, "approve")

    def dismiss_check(self, check_id: str) -> dict:
        with self._lock:
            self.ledger.resolve_check(self.shop_id, check_id, "dismissed")
            return self._response(AgentResult("cancelled"), "", None, 1.0, None)

    def undo(self, entry_id: str) -> dict:
        with self._lock:
            ctx = self.ctx("manual")
            try:
                res = undo_entry(ctx, entry_id)
            except (ToolFailed, LedgerError):
                res = AgentResult("answer", t(self.lang, "nothing_to_undo"))
            return self._response(res, "", None, 1.0, "undo")

    def set_mode(self, mode: str) -> dict:
        with self._lock:
            if mode in {"command", "counter"}:
                self.session.mode = mode
                self.session.counter_paused = False
                self.session.counter.reset()
            return self.snapshot()

    def manual(self, payload: dict) -> dict:
        """Keypad fallback. Still read back as a card; nothing saves without confirmation."""
        with self._lock:
            ctx = self.ctx("manual")
            action = payload.get("action")
            d: Draft
            if action in {"sale", "stock_in"}:
                prod = ctx.product(payload.get("product_id"))
                if not prod:
                    return self._response(AgentResult("not_understood", t(self.lang, "keypad")), "", None, 1.0, None, fallback="keypad")
                line = DraftLine(prod["id"], prod["name"], qty=_num(payload.get("qty")), unit=prod["unit"],
                                 unit_price=_num(payload.get("unit_price")))
                d = Draft(action, [line], source="manual", payment_mode=payload.get("payment_mode"))
            elif action == "payment":
                d = Draft("payment", [], source="manual", amount=_num(payload.get("amount")))
            else:
                return self._response(AgentResult("ignored"), "", None, 1.0, None)
            cust = ctx.customer(payload.get("customer_id"))
            if cust:
                d.customer_id, d.customer_name = cust["id"], cust["name"]
            res = self._apply_result(process_drafts([d], ctx), ctx)
            return self._response(res, "", None, 1.0, "manual")

    # ------------------------------------------------------------ outputs
    def _response(self, res: AgentResult, text: str, norm: Normalized | None, conf: float, intent: str | None,
                  fallback: str = "none", speak_when_quiet: bool = False) -> dict:
        s = self.session
        if res.speak:
            s.last_spoken = res.speak
        cards = res.cards or (s.pending_cards if res.status == "needs_confirmation" else [])
        question = res.question or (s.pending_question or {}).get("question") if res.status in {"question", "not_understood"} else res.question
        return {
            "turn_id": f"turn_{uuid.uuid4().hex[:10]}",
            "transcript": text,
            "normalized": norm.text if norm else "",
            "confidence": round(conf, 3),
            "intent": intent,
            "status": res.status if res.status != "error" else "error",
            "speak": res.speak,
            "speak_when_quiet": speak_when_quiet,
            "sound": res.sound,
            "cards": [public_card(c) for c in cards],
            "question": question,
            "saved": [self._entry_json(e) for e in res.saved],
            "fallback": fallback,
            "state": self.snapshot(),
        }

    def snapshot(self) -> dict:
        shop = self.ledger.shop(self.shop_id)
        today = self.ledger.entries(self.shop_id, since=day_start(0), include_inactive=True, limit=200)
        sales_today = sum(e["total"] for e in today if e["type"] == "sale" and e["status"] == "active")
        udhaar = sum(v for v in self.ledger.balances(self.shop_id).values() if v > 0)
        low = self.bus.call("restock", "low_stock")
        s = self.session
        return {
            "shop": {"id": shop["id"], "name": shop["name"], "language": shop["language"]},
            "mode": s.mode,
            "counter_paused": s.counter_paused,
            "tiles": {"sales_today": round(sales_today, 2), "udhaar_total": round(udhaar, 2), "low_stock_count": len(low)},
            "activity": [self._entry_json(e) for e in today],
            "check_tray": [
                {"id": c["id"], "created_at": _iso(c["created_at"]), "transcript": c["transcript"], "reason": c["reason"],
                 "card": public_card(c["card"]) if c.get("card") else None}
                for c in self.ledger.open_checks(self.shop_id)
            ],
            "pending_cards": [public_card(c) for c in s.pending_cards],
            "pending_question": (s.pending_question or {}).get("question"),
        }

    def _entry_json(self, e: dict) -> dict:
        return {
            "id": e["id"], "type": e["type"], "status": e["status"], "payment_mode": e["payment_mode"],
            "customer": {"id": e["customer_id"], "name": e.get("customer_name")} if e.get("customer_id") else None,
            "total": e["total"], "created_at": _iso(e["created_at"]), "time_label": time_label(e["created_at"]),
            "items": e["items"], "amends_entry_id": e["amends_entry_id"], "source": e["source"], "label": _label(e),
        }

    def summary(self) -> dict:
        with self._lock:
            return briefing(self.ctx())


# ------------------------------------------------------------------ helpers
def public_card(card: dict) -> dict:
    return {k: v for k, v in card.items() if not k.startswith("_")}


def _pending_card(pending: dict, ctx: TurnContext) -> dict | None:
    if not pending or not pending.get("draft"):
        return None
    d = Draft.from_dict(pending["draft"])
    card = build_card(d, ctx)
    return card


def _vocab_hit_rate(p: Parsed) -> float:
    toks = [tk for tk in p.norm.tokens if tk.kind == "word"]
    if not toks:
        return 1.0
    covered = set()
    for it in p.items:
        covered.update(range(it.start, it.end))
    known = sum(1 for k, tk in enumerate(p.norm.tokens) if tk.kind == "word" and (tk.norm in STOPWORDS or k in covered))
    return known / len(toks)


def _iso(ts) -> str:
    return ts.isoformat() if hasattr(ts, "isoformat") else str(ts)


def _num(v) -> float | None:
    try:
        return float(v) if v is not None and v != "" else None
    except (TypeError, ValueError):
        return None


def _label(e: dict) -> str:
    if e["type"] == "void":
        return "Undo"
    prefix = {"stock_in": "Stock", "sale": "Bikri", "payment": "Payment", "opening": "Opening"}.get(e["type"], e["type"])
    mode = f" · {e['payment_mode']}" if e["type"] == "sale" and e.get("payment_mode") else ""
    return f"{prefix}: {entry_label(e)} · ₹{fmt_num(e['total'])}{mode}"
