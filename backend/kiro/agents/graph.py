"""LangGraph wiring: Jev routes each turn to one specialist.

    START → route ─┬─ inventory   (stock in, stock queries)
                   ├─ sales       (sales, payments, udhaar/sales/price questions)
                   ├─ correction  (amend, undo, "Kaunsa?" answers)
                   ├─ restock     (low-stock list)
                   ├─ summary     (morning briefing)
                   └─ control     (counter on/off, "rehne do", chit-chat, not understood)
                                         → END

When a question is pending, `route` reads the turn as its answer and resumes the agent
that asked (the draft travels in the pending state). Turns Jev can't route confidently go
to the LLM fallback; its parse is re-grounded with the same entity matcher.
"""

from __future__ import annotations

from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from ..config import settings
from ..i18n import t
from ..nlu.matcher import decide, rank
from ..nlu.normalizer import Token, yes_no
from ..nlu.parser import ItemMention, Parsed, candidates_from
from . import correction, inventory, restock, sales, summary
from .actions import PAY_VERBS, SALE_VERBS, STOCK_VERBS, process_drafts, split_actions
from .common import AgentResult, Draft, TurnContext
from .fill import apply_answer
from .jev import Jev
from .llm import LLMParse, LLMRouter

NODE_FOR_INTENT = {
    "stock_in": "inventory", "stock_query": "inventory",
    "sale": "sales", "payment": "sales", "udhaar_query": "sales", "sales_query": "sales", "price_query": "sales",
    "correction": "correction", "undo": "correction",
    "restock_query": "restock", "summary_query": "summary",
    "counter_off": "control", "counter_on": "control", "refusal": "control", "other": "control",
}
ACTION_INTENTS = {"stock_in", "sale", "payment", "correction", "undo", "counter_off", "counter_on"}


class GraphState(TypedDict, total=False):
    ctx: TurnContext
    parsed: Parsed
    pending: dict | None
    answer_option: str | None
    intent: str
    confidence: float
    route_source: str
    node: str
    abandoned: dict | None
    result: AgentResult


class KiroGraph:
    def __init__(self, jev: Jev, llm: LLMRouter):
        self.jev = jev
        self.llm = llm
        g = StateGraph(GraphState)
        g.add_node("route", self._route)
        g.add_node("inventory", self._wrap(self._inventory))
        g.add_node("sales", self._wrap(self._sales))
        g.add_node("correction", self._wrap(correction.handle))
        g.add_node("restock", self._wrap(restock.handle))
        g.add_node("summary", self._wrap(summary.handle))
        g.add_node("control", self._wrap(self._control))
        g.add_edge(START, "route")
        g.add_conditional_edges("route", lambda s: s["node"],
                                {n: n for n in ("inventory", "sales", "correction", "restock", "summary", "control")})
        for n in ("inventory", "sales", "correction", "restock", "summary", "control"):
            g.add_edge(n, END)
        self.app = g.compile()

    def run(self, ctx: TurnContext, parsed: Parsed, pending: dict | None, answer_option: str | None = None) -> GraphState:
        return self.app.invoke({"ctx": ctx, "parsed": parsed, "pending": pending, "answer_option": answer_option, "abandoned": None})

    # ------------------------------------------------------------------ route
    def _route(self, state: GraphState) -> dict[str, Any]:
        p = state["parsed"]
        pending = state.get("pending")
        jr = self.jev.classify(p)
        if pending:
            if state.get("answer_option") or _looks_like_answer(p, pending) or not (
                jr.intent in ACTION_INTENTS and jr.confidence >= 0.9
            ):
                owner = pending.get("owner", "sales")
                return {"node": owner, "intent": "answer", "confidence": 1.0, "route_source": "answer"}
            # a clear new command replaces the open question; its draft goes to "Check karo"
            state_update: dict[str, Any] = {"abandoned": pending, "pending": None}
        else:
            state_update = {}

        intent, conf = route_intent(p, jr)
        source = "jev"
        if conf < settings.jev_min_confidence:
            llm_parse = self.llm.route(p.norm.raw, [x["name"] for x in state["ctx"].products],
                                       [x["name"] for x in state["ctx"].customers], None) if self.llm.available else None
            if llm_parse is not None:
                intent, conf, source = llm_parse.intent, 0.8, "llm"
                _merge_llm(p, llm_parse, state["ctx"])
            elif conf < 0.35:
                intent = "other"
        return {**state_update, "node": NODE_FOR_INTENT.get(intent, "control"), "intent": intent, "confidence": conf, "route_source": source}

    # ------------------------------------------------------------- wrappers
    @staticmethod
    def _wrap(fn):
        def node(state: GraphState) -> dict[str, Any]:
            return {"result": fn(state)}
        return node

    def _resume_fill(self, state: GraphState) -> AgentResult:
        ctx = state["ctx"]
        pending = state["pending"]
        draft, outcome = apply_answer(pending, state["parsed"], ctx, state.get("answer_option"))
        if outcome == "cancelled":
            return AgentResult("cancelled", t(ctx.lang, "cancelled"))
        if outcome == "unanswered" or draft is None:
            return AgentResult("not_understood", pending["question"]["prompt"], question=pending["question"], pending=pending)
        siblings = [Draft.from_dict(d) for d in pending.get("extra", {}).get("siblings", [])]
        pos = pending.get("extra", {}).get("position", 0)
        drafts = siblings[:pos] + [draft] + siblings[pos:]
        return process_drafts(drafts, ctx)

    def _inventory(self, state: GraphState) -> AgentResult:
        return self._resume_fill(state) if state.get("pending") and state["intent"] == "answer" else inventory.handle(state)

    def _sales(self, state: GraphState) -> AgentResult:
        return self._resume_fill(state) if state.get("pending") and state["intent"] == "answer" else sales.handle(state)

    def _control(self, state: GraphState) -> AgentResult:
        ctx = state["ctx"]
        intent = state["intent"]
        if intent == "counter_off":
            return AgentResult("answer", t(ctx.lang, "counter_off"))
        if intent == "counter_on":
            return AgentResult("answer", t(ctx.lang, "counter_on"))
        if intent == "refusal":
            return AgentResult("cancelled", None)
        return AgentResult("not_understood", t(ctx.lang, "not_understood"))


PAST_MARKERS = {"tha", "the", "thi", "था", "थे", "थी", "was", "were"}


def route_intent(p: Parsed, jr) -> tuple[str, float]:
    """Jev's guess plus a few deterministic overrides that are cheaper than more data."""
    intent, conf = jr.intent, jr.confidence
    words = {tk.norm for tk in p.norm.tokens}
    # "100 nahi 150 diye the": a repaired value in the past tense is a correction of a saved entry
    if p.norm.repairs and words & PAST_MARKERS:
        return "correction", max(conf, 0.9)
    # an explicit action verb beats the statistical guess ("Lux sabun 5 becha" is a sale)
    if intent in {"stock_in", "sale", "payment"}:
        split = split_actions(p, intent)
        verb_actions = {a for a, _ in split} if len(split) > 1 else _verb_class(p)
        if len(verb_actions) == 1 and intent not in verb_actions:
            intent = next(iter(verb_actions))
    return intent, conf


def _verb_class(p: Parsed) -> set[str]:
    words = {tk.norm for tk in p.norm.tokens}
    found = set()
    if words & STOCK_VERBS:
        found.add("stock_in")
    if words & (SALE_VERBS - {"le", "liya", "liye", "gaya", "gaye"}):
        found.add("sale")
    if words & PAY_VERBS and not p.items:
        found.add("payment")
    return found


def _looks_like_answer(p: Parsed, pending: dict) -> bool:
    kind = pending["question"]["kind"]
    if yes_no(p.norm) is not None:
        return True
    if kind in {"quantity", "price"}:
        if not p.norm.numbers:
            return False
        draft = pending.get("draft") or {}
        idx = pending.get("slot", {}).get("index")
        asked_pid = draft["lines"][idx]["product_id"] if draft and idx is not None and idx < len(draft.get("lines", [])) else None
        other_item = any(it.product_id != asked_pid for it in p.items) or bool(p.unknown_phrases)
        return not other_item and len(p.norm.tokens) <= 5
    if kind in {"customer", "choose_customer"}:
        return p.customer is not None or len(p.norm.tokens) <= 3 or p.payment_mode is not None
    if kind in {"choose_product", "choose_entry"}:
        words = {tk.norm for tk in p.norm.tokens}
        if p.norm.repairs or words & {"tha", "the", "thi", "nahi", "galat", "hatao", "aaye", "becha", "beche"}:
            return False  # a fresh correction / command, not a pick
        return len(p.norm.tokens) <= 4
    return len(p.norm.tokens) <= 3


def _merge_llm(p: Parsed, lp: LLMParse, ctx: TurnContext) -> None:
    """Ground an LLM parse in the real catalogue; fill only what the rule parser missed."""
    if not p.items and lp.items:
        prods = candidates_from(ctx.products)
        for it in lp.items[:10]:
            m = decide(rank(it.name, prods))
            p.items.append(ItemMention(0, 0, it.name, m, qty=it.qty, unit=it.unit, price=it.price, price_kind=it.price_kind))
    if p.customer is None and lp.customer:
        p.customer = decide(rank(lp.customer, candidates_from(ctx.customers)))
        p.customer_query = lp.customer
    p.payment_mode = p.payment_mode or lp.payment_mode
    if lp.amount and not p.amounts:
        p.amounts.append((lp.amount, False))
    if lp.intent == "correction" and lp.new_value is not None and not p.norm.numbers:
        # give the correction agent the numbers the LLM heard
        if lp.old_value is not None:
            p.norm.repairs.append((lp.old_value, lp.new_value))
        p.norm.tokens.append(Token(str(lp.new_value), str(lp.new_value), "num", lp.new_value))
