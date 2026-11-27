"""Turning a parsed utterance into one or more drafts, and running drafts through slot
filling. "Bees Parle-G aaye aur do Maggi beche" becomes two drafts (stock_in + sale) that
are read back together and confirmed as one group."""

from __future__ import annotations

import copy

from ..nlu.parser import CLAUSE_BREAKS, Parsed
from .common import AgentResult, Draft, TurnContext, cards_result, draft_from_parsed
from .fill import next_gap

STOCK_VERBS = {"aaye", "aaya", "aayi", "aa", "jodo", "jod", "joda", "received", "receive", "vanthathu", "vanthana", "ser",
               "এলো", "এসেছে", "आए", "आया", "आई", "stock", "came", "arrived", "mangwaya", "manga", "supplier",
               "distributor", "godown", "delivery"}
SALE_VERBS = {"becha", "beche", "bechi", "bika", "bike", "biki", "sold", "sell", "gaya", "gaye", "vittom", "বিক্রি", "बेचे",
              "बेचा", "बिका", "le", "liya", "liye"}
PAY_VERBS = {"jama", "chukaya", "chukaye", "paid", "pay", "mile", "mila", "payment", "wapas", "waapas", "kodutthaar",
             "dilen", "dilo", "जमा", "मिले", "चुकाया"}

ACTION_OWNER = {"stock_in": "inventory", "sale": "sales", "payment": "sales"}


def _clause_ids(p: Parsed) -> list[int]:
    cid, out = 0, []
    for tok in p.norm.tokens:
        if tok.norm in CLAUSE_BREAKS:
            cid += 1
        out.append(cid)
    return out


def split_actions(p: Parsed, intent: str) -> list[tuple[str, Parsed]]:
    """Return [(action, sub-parse)]. Usually one; two when a sentence holds two actions."""
    clause_of = _clause_ids(p)
    n_clauses = (clause_of[-1] + 1) if clause_of else 1
    classes: list[str | None] = [None] * n_clauses
    for k, tok in enumerate(p.norm.tokens):
        c = clause_of[k]
        if tok.norm in STOCK_VERBS:
            classes[c] = "stock_in"
        elif tok.norm in PAY_VERBS:
            classes[c] = classes[c] or "payment"
        elif tok.norm in SALE_VERBS:
            classes[c] = classes[c] or "sale"
    # clauses without a verb take the next verb (Hindi puts the verb last), else the previous one
    for c in range(n_clauses):
        if classes[c] is None:
            nxt = next((classes[x] for x in range(c + 1, n_clauses) if classes[x]), None)
            prv = next((classes[x] for x in range(c - 1, -1, -1) if classes[x]), None)
            classes[c] = nxt or prv
    distinct = {c for c in classes if c}
    if len(distinct) <= 1 or intent not in {"stock_in", "sale", "payment"}:
        return [(intent, p)]

    out: list[tuple[str, Parsed]] = []
    for action in ("stock_in", "sale", "payment"):
        if action not in distinct:
            continue
        sub = copy.copy(p)
        sub.items = [it for it in p.items if classes[clause_of[it.start]] == action]
        if action == "payment":
            if p.customer is None or sub.items:
                continue
            sub.items = []
        else:
            sub.amounts = [] if any(c == "payment" for c in classes) else p.amounts
            if not sub.items:
                continue
        if action == "stock_in":
            sub.customer, sub.payment_mode = None, None
        out.append((action, sub))
    return out or [(intent, p)]


def drafts_for(p: Parsed, intent: str, ctx: TurnContext) -> list[Draft]:
    return [draft_from_parsed(action, sub, ctx) for action, sub in split_actions(p, intent)]


def process_drafts(drafts: list[Draft], ctx: TurnContext) -> AgentResult:
    """Ask the first missing detail across all drafts; when none is missing, read back."""
    for i, d in enumerate(drafts):
        gap = next_gap(d, ctx, ACTION_OWNER.get(d.action, "sales"))
        if gap is not None:
            if gap.pending is not None:
                gap.pending["extra"]["siblings"] = [x.to_dict() for j, x in enumerate(drafts) if j != i]
                gap.pending["extra"]["position"] = i
            return gap
    return cards_result(drafts, ctx)
