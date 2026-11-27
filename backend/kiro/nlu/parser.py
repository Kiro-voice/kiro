"""Slot extraction: normalised tokens → items, quantities, prices, customer, payment mode.

Rule-based on purpose: it is fast (< 5 ms), deterministic, testable and works offline.
The LLM fallback (agents/llm.py) only runs when Jev can't route a turn confidently.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .matcher import ASK_SCORE, Candidate, MatchResult, decide, rank, surface_key
from .normalizer import Normalized, Token

STOPWORDS = set(
    """
    aaye aaya aayi aaye. aa gaye gaya gayi gye liye liya li diye diya di de dena dedo dijiye lo le lena lelo becha beche
    bechi bechna bika bike biki bikri sale sold sell bought buy kharida kharide kharidi stock mein me main mai add jodo
    jod joda jode daal daalo dalo likh likho likhna likha likhe likhdo ka ke ki ko se ne hai hain tha the thi wo woh vo jo
    ye yeh is us aur and plus with bhi kitna kitne kitni kya kaun kis kaunsa kahan bacha bache bachi baaki baki udhaar
    udhar udhari credit khaate khata khaata khate naam cash nakad nagad upi paytm gpay phonepe online scan total sab
    sabka sirf only please haan han haa nahi nahin nai na theek thik sahi ok okay hatao hata hatado pichla pichle
    pichhla wala wale waala waale wali last galat actually aaj kal today yesterday saaman samaan maal chahiye rate price
    daam dam kimat keemat hua hue hui ho gaya karo kar kardo karna diye. ab abhi phir fir bas aur. kitna. aapka apna
    mera humara uska unka unke iska unko usko inko is. tu tum aap main hum the. a an the of for to in on at is are was
    were add added came got give gave take took sold sell paid pay payment received from by me my his her their
    rupaye rehne rahne do chhodo chodo mat batao bolo bataiye dikhao suno sun kiro jaldi zara thoda bhaiya.
    jama jamaa wapas waapas lauta lautaye mile mila payment chuka chukaya bharpai account khatey kitnaa
    tha. na. ki. le. lo. ji. jee hello hi arre arey accha acha achha hmm haanji chalo chal dena dijiye kardo kar-do de-do lijiye
    bhaiya. dedo. lelo. yeh. lo. bas. aur. ek-dum ekdum pakka done
    आए आया आई दिए दिया बेचे बेचा में का के की को से ने है हैं था थे और उधार खाते खाता कितने कितना बचे बचा क्या जोड़ो लिखो
    वाला वाले नहीं हाँ जी चाहिए दो दे दीजिए लो ले हटाओ पिछला गलत कौन किस किसका बाकी जमा
    வந்தது வந்தன கொடு கொடுத்தார் கணக்கு கடன் எவ்வளவு இருக்கு விற்றது சேர் மற்றும் மீதி யார்
    vanthathu kodu kodutthaar kanakku kadan evlo irukku vittom ser meedhi yaar
    এলো এসেছে দিলাম দিয়েছে নিল খাতায় খাতা বাকি কত আছে বিক্রি যোগ আর ধার কে কার
    elo eseche dilam diyeche nilo khatay baki koto ache bikri jog dhar kar
    """.split()
)

UDHAAR_WORDS = {"udhaar", "udhar", "udhari", "khaate", "khata", "khaata", "khate", "khatey", "credit", "naam", "उधार", "खाते", "खाता", "கடன்", "கணக்கு", "kadan", "kanakku", "ধার", "খাতায়", "khatay", "dhar"}
UPI_WORDS = {"upi", "paytm", "gpay", "phonepe", "online", "scan", "qr", "यूपीआई", "யூபிஐ", "ইউপিআই"}
CASH_WORDS = {"cash", "nakad", "nagad", "naqad", "kash", "कैश", "नकद", "கேஷ்", "ক্যাশ", "rokda"}
CUSTOMER_MARKERS = {"ka", "ke", "ki", "ko", "se", "ne", "naam", "khaate", "khata", "का", "के", "की", "को", "से", "ने"}
UNIT_PRICE_MARKERS = {"wala", "wale", "waala", "waale", "wali", "each", "per", "vala", "vale", "वाला", "वाले"}
TOTAL_PRICE_MARKERS = {"ka", "ke", "ki", "का", "के", "की"}
CLAUSE_BREAKS = {"aur", "and", "plus", ",", "और", "மற்றும்", "আর", "ar", "phir", "fir", "also", "bhi"}

HANDOVER_CUES = [("le", "lo"), ("ye", "lo"), ("yeh", "lo"), ("lijiye",), ("le", "lijiye"), ("rakh", "lo"), ("le", "jao"),
                 ("lelo",), ("pakdo",), ("take",), ("here",), ("dilam",), ("nao",), ("eduthukko",), ("vachukko",)]
REFUSAL_CUES = [("rehne", "do"), ("rahne", "do"), ("nahi", "chahiye"), ("mat", "do"), ("chhodo",), ("chodo",),
                ("baad", "mein"), ("no", "thanks"), ("vendam",), ("lagbe", "na"), ("रहने", "दो"), ("नहीं", "चाहिए")]
PRICE_QUESTION_CUES = [("kitne", "ka"), ("kitne", "ki"), ("kitna", "hai"), ("kitne", "ke"), ("kya", "rate"), ("rate",),
                       ("daam",), ("how", "much"), ("price",), ("evlo",), ("koto",), ("कितने", "का"), ("kitne", "mein")]
AGREEMENT_CUES = [("theek", "hai"), ("thik", "hai"), ("chalo",), ("done",), ("ok",), ("accha",), ("pakka",), ("de", "do")]


@dataclass
class ItemMention:
    start: int
    end: int
    query: str
    match: MatchResult
    qty: float | None = None
    qty_confusable: bool = False
    unit: str | None = None
    price: float | None = None
    price_kind: str | None = None  # unit | total
    price_confusable: bool = False

    @property
    def product_id(self) -> str | None:
        return self.match.best.id if self.match.status == "selected" and self.match.best else None


@dataclass
class Parsed:
    norm: Normalized
    items: list[ItemMention] = field(default_factory=list)
    customer: MatchResult | None = None
    customer_query: str | None = None
    payment_mode: str | None = None
    amounts: list[tuple[float, bool]] = field(default_factory=list)  # free money amounts (value, confusable)
    loose_numbers: list[tuple[float, bool]] = field(default_factory=list)
    unknown_phrases: list[str] = field(default_factory=list)
    delex: str = ""
    handover: bool = False
    refusal: bool = False
    price_question: bool = False
    agreement: bool = False

    @property
    def has_commerce_words(self) -> bool:
        """Product, number or money word present (Counter mode discards turns without one)."""
        return bool(self.items or self.amounts or self.loose_numbers or self.norm.numbers
                    or any(t.kind == "money" for t in self.norm.tokens))

    @property
    def any_confusable(self) -> bool:
        return any(i.qty_confusable or i.price_confusable for i in self.items) or any(c for _, c in self.amounts)


def _has_seq(words: list[str], seq: tuple[str, ...]) -> bool:
    n = len(seq)
    return any(tuple(words[i : i + n]) == seq for i in range(len(words) - n + 1))


def parse(norm: Normalized, products: list[Candidate], customers: list[Candidate]) -> Parsed:
    toks = norm.tokens
    p = Parsed(norm=norm)
    words = [t.norm for t in toks]
    p.handover = any(_has_seq(words, s) for s in HANDOVER_CUES)
    p.refusal = any(_has_seq(words, s) for s in REFUSAL_CUES)
    p.price_question = any(_has_seq(words, s) for s in PRICE_QUESTION_CUES)
    p.agreement = any(_has_seq(words, s) for s in AGREEMENT_CUES)

    for w in words:
        if w in UDHAAR_WORDS:
            p.payment_mode = "udhaar"
        elif w in UPI_WORDS:
            p.payment_mode = p.payment_mode or "upi"
        elif w in CASH_WORDS:
            p.payment_mode = p.payment_mode or "cash"

    # ---- entity spans over runs of content words
    is_content = [t.kind == "word" and t.norm not in STOPWORDS and not t.norm.endswith(".") for t in toks]
    spans: list[tuple[int, int, str, MatchResult, float]] = []  # start, end, kind, match, score
    i = 0
    while i < len(toks):
        if not is_content[i]:
            i += 1
            continue
        j = i
        while j < len(toks) and is_content[j]:
            j += 1
        spans.extend(_segment(toks, i, j, products, customers))
        i = j

    used_customer = False
    for start, end, kind, m, _score in sorted(spans, key=lambda s: s[0]):
        query = " ".join(t.text for t in toks[start:end])
        if kind == "customer" and not used_customer:
            p.customer, p.customer_query = m, query
            used_customer = True
        elif kind == "product":
            p.items.append(ItemMention(start, end, query, m))
        elif kind == "unknown":
            p.unknown_phrases.append(query)

    # product self-repair: "Maggi nahi Parle-G" → keep the last
    p.items = _item_self_repair(p.items, toks)
    _attach_numbers(p, toks)
    p.delex = _delex(toks, p)
    return p


def _segment(toks: list[Token], i: int, j: int, products: list[Candidate], customers: list[Candidate]):
    """Greedy best-first segmentation of toks[i:j] into product/customer spans."""
    out = []
    free = set(range(i, j))
    while free:
        best = None
        for s in range(i, j):
            for e in range(s + 1, min(j, s + 4) + 1):
                if not all(k in free for k in range(s, e)):
                    continue
                phrase = " ".join(t.norm for t in toks[s:e])
                for kind, cands in (("product", products), ("customer", customers)):
                    if not cands:
                        continue
                    ranked = rank(phrase, cands)
                    if not ranked:
                        continue
                    score = ranked[0][1]
                    nxt = toks[e].norm if e < len(toks) else ""
                    if kind == "customer":
                        if nxt in CUSTOMER_MARKERS or any(t.norm in {"ji", "aunty", "babu", "bhaiya", "didi", "anna", "da"} for t in toks[s:e]):
                            score += 0.04
                        else:
                            score -= 0.06
                    else:
                        prev = toks[s - 1] if s > 0 else None
                        if prev is not None and prev.kind == "num":
                            score += 0.03
                    key = (score, e - s)
                    if best is None or key > best[0]:
                        best = (key, s, e, kind, ranked)
        if best is None:
            break
        (score, _len), s, e, kind, ranked = best
        if score < ASK_SCORE:
            break
        out.append((s, e, kind, decide(ranked), score))
        free -= set(range(s, e))
    # contiguous leftovers with no entity → unknown phrase (e.g. a new product name)
    run: list[int] = []
    for k in range(i, j + 1):
        if k < j and k in free:
            run.append(k)
            continue
        if run:
            phrase = " ".join(toks[x].norm for x in run)
            if len(surface_key(phrase)) >= 3:
                out.append((run[0], run[-1] + 1, "unknown", MatchResult("unknown", None, 0.0, []), 0.0))
            run = []
    return out


def _item_self_repair(items: list[ItemMention], toks: list[Token]) -> list[ItemMention]:
    from .normalizer import REPAIR_CUES

    keep: list[ItemMention] = []
    for it in items:
        if keep:
            prev = keep[-1]
            between = [t for t in toks[prev.end : it.start] if t.kind not in {"punct", "num", "unit"}]
            if between and all(t.norm in REPAIR_CUES for t in between):
                keep[-1] = it
                continue
        keep.append(it)
    return keep


def _attach_numbers(p: Parsed, toks: list[Token]) -> None:
    items = p.items
    owner: dict[int, ItemMention] = {}
    clause_of = _clauses(toks)

    def is_money(k: int) -> tuple[bool, str | None]:
        nxt = toks[k + 1] if k + 1 < len(toks) else None
        nxt2 = toks[k + 2] if k + 2 < len(toks) else None
        prev = toks[k - 1] if k > 0 else None
        if prev is not None and prev.kind == "money":  # "₹ 20", "rs 20"
            return True, "total"
        if toks[k].text.startswith("₹"):
            return True, "total"
        if nxt is not None and nxt.kind == "money":
            if nxt2 is not None and nxt2.norm in UNIT_PRICE_MARKERS:
                return True, "unit"
            return True, "total"
        if nxt is not None and nxt.norm in UNIT_PRICE_MARKERS:
            return True, "unit"
        if nxt is not None and nxt.norm in TOTAL_PRICE_MARKERS and toks[k].unit is None:
            # "100 ka" = worth 100 … but "Gupta ji ke" is a customer marker, and "2 ki" after an item is rare
            return True, "total"
        return False, None

    nums = [k for k, t in enumerate(toks) if t.kind == "num"]
    for k in nums:
        t = toks[k]
        money, kind = is_money(k)
        target = _nearest_item(items, k, clause_of, toks)
        if money:
            if target is not None and target.price is None:
                target.price, target.price_kind, target.price_confusable = t.value, kind, t.confusable
                owner[k] = target
            else:
                p.amounts.append((t.value or 0.0, t.confusable))
            continue
        if target is not None and target.qty is None:
            target.qty, target.qty_confusable, target.unit = t.value, t.confusable, t.unit
            owner[k] = target
        else:
            p.loose_numbers.append((t.value or 0.0, t.confusable))


def _clauses(toks: list[Token]) -> list[int]:
    cid, out = 0, []
    for t in toks:
        if t.norm in CLAUSE_BREAKS:
            cid += 1
        out.append(cid)
    return out


def _nearest_item(items: list[ItemMention], k: int, clause_of: list[int], toks: list[Token]) -> ItemMention | None:
    best, best_d = None, 99
    for it in items:
        if clause_of[it.start] != clause_of[k] and clause_of[it.end - 1] != clause_of[k]:
            continue
        if k < it.start:
            d = it.start - k
            # a number before the item counts as its quantity ("20 Parle-G"); penalise intervening words
            d += sum(1 for x in toks[k + 1 : it.start] if x.kind == "word" and x.norm not in {"packet", "wala", "wale"})
        else:
            d = k - it.end + 1 + 0.5  # prefer numbers before the item on ties
        if d < best_d:
            best, best_d = it, d
    return best


def _delex(toks: list[Token], p: Parsed) -> str:
    marks: dict[int, str] = {}
    for it in p.items:
        for k in range(it.start, it.end):
            marks[k] = "ITEM" if k == it.start else ""
    if p.customer is not None and p.customer_query:
        q = p.customer_query.split()
        for k in range(len(toks) - len(q) + 1):
            if [x.text for x in toks[k : k + len(q)]] == q:
                for x in range(k, k + len(q)):
                    marks[x] = "CUST" if x == k else ""
                break
    out = []
    for k, t in enumerate(toks):
        if k in marks:
            if marks[k]:
                out.append(marks[k])
        elif t.kind == "num":
            nxt = toks[k + 1] if k + 1 < len(toks) else None
            out.append("MONEY" if nxt is not None and (nxt.kind == "money" or nxt.norm in TOTAL_PRICE_MARKERS) else "NUM")
        elif t.kind == "money":
            out.append("RS")
        elif t.kind == "punct":
            continue
        else:
            out.append(t.norm)
    return " ".join(out)


def candidates_from(rows: list[dict]) -> list[Candidate]:
    return [Candidate(r["id"], r["name"], tuple(r.get("aliases") or ())) for r in rows]
