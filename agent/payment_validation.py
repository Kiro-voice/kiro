"""Check bill payment proposals against the owner's actual words before SQLite.

Quotes bind numeric allocations to the request. Words-only amounts still need
readback: this is an evidence check, not a second speech/translation model.
"""
import re

from store.names import mentioned
from store.transactions import paise

PAYMENT_WORDS = {
    "cash": r"cash|कैश|नकद|नगद|ನಗದು|ரொக்கம்|নগদ",
    "upi": r"upi|यूपीआई|यू\s*पी\s*आई|online|ऑनलाइन|phonepe|फोनपे|gpay|paytm|ಯುಪಿಐ|யுபிஐ|ইউপিআই",
    "udhaar": r"udhaar|udhar|credit|उधार|ಸಾಲ|கடன்|ধার|বাকি",
}


# Money coming back for old udhaar ("उधार में से 100 वापस कर गए") is a repayment, not this bill's payment.
REPAYMENT_WORDS = r"वापस|लौटा|चुका|जमा|वसूल|wapas|vapas|lauta|chuka|jama|vasool|collect|paid back|returned"
CLAUSE_BREAK = r"[।!?;,\n]|(?<!\d)\.|\.(?!\d)|\s(?:और|aur|and|फिर|phir)\s"


def bill_text(source, items, other_items=()):
    """The part of the request about this bill. A clause naming no item belongs to the item named before it
    ("2 बिसलेरी बिकीं, वो cash में हैं"); clauses about other items or a repayment are left out.
    When one item is in two bills ("1 अमूल बटर cash में बेचे और सौरव ने 2 अमूल बटर उधार लिए"), the clause
    whose number matches this bill's quantity is this bill's."""
    quantities = {line["item"]: line.get("quantity") if line.get("quantity") is not None else line.get("rupees") for line in items}
    clauses = re.split(CLAUSE_BREAK, source)
    repeated = {name for name in quantities if sum(mentioned(clause, name) for clause in clauses) > 1}
    kept, ours = [], True
    for clause in clauses:
        named = [name for name in quantities if mentioned(clause, name)]
        if named:
            numbers = {float(number) for number in re.findall(r"\d+(?:\.\d+)?", clause)}
            ambiguous = [name for name in named if name in repeated and quantities[name] is not None]
            ours = not (ambiguous and numbers) or any(float(quantities[name]) in numbers for name in ambiguous)
        elif re.search(REPAYMENT_WORDS, clause, re.IGNORECASE) or any(mentioned(clause, name) for name in other_items):
            ours = False
        if ours:
            kept.append(clause)
    return " ".join(kept) if kept else source


def has_mode(text, mode):
    return re.search(r"(?<!\w)(?:" + PAYMENT_WORDS[mode] + r")(?!\w)", text, re.IGNORECASE) is not None


def evidence_tokens(text):
    # Preserve numbers and meaningful words; currency fillers and punctuation do not change evidence.
    text = text.casefold()
    for currency in ("रुपये", "रुपए", "रुपया", "rupees", "rupee", "₹"):
        text = text.replace(currency, " ")
    for mode, pattern in PAYMENT_WORDS.items():
        text = re.sub(r"(?<!\w)(?:" + pattern + r")(?!\w)", mode, text, flags=re.IGNORECASE)
    return re.findall(r"[+-]?\d+(?:\.\d+)?|[^\W\d_]+", text)


def quote_in_source(quote, source):
    quote_words, source_words = evidence_tokens(quote), evidence_tokens(source)
    return bool(quote_words) and any(source_words[index:index + len(quote_words)] == quote_words
                                    for index in range(len(source_words) - len(quote_words) + 1))


def validate_payments(arguments, quotes, source, other_items=()):
    """Return a structured retry or the risks requiring an explicit readback."""
    if not source:
        return {"status": "not_saved", "reason": "missing_payment_source", "question": "बिल और भुगतान फिर से साफ़ बताइए।"}, []
    bill = bill_text(source, arguments.get("items", []), other_items)
    spoken = {mode for mode in PAYMENT_WORDS if has_mode(bill, mode)}
    provided = {mode for mode in PAYMENT_WORDS if arguments.get(mode) is not None and arguments[mode] != 0}
    missing_modes = spoken - provided
    # Entirely unspecified cash uses the existing cash-sale default, only when no other mode was spoken.
    cash_word = "(?:" + PAYMENT_WORDS["cash"] + ")"
    cash_amount_spoken = re.search(r"\d+(?:\.\d+)?\s*(?:रुपये|रुपया|rupees?|rs\.?|₹)?\s*" + cash_word +
                                  r"|" + cash_word + r"\s*(?:में|से|me|mein|se)?\s*₹?\s*\d", bill, re.IGNORECASE)
    if spoken <= {"cash"} and not cash_amount_spoken and all(arguments.get(mode) is None for mode in PAYMENT_WORDS):
        return None, []
    if missing_modes:
        return {"status": "invalid_tool_call", "reason": "payment_method_omitted",
                "next": f"The owner's words for these items: “{bill.strip()}”. They mention {sorted(missing_modes)}. "
                        "If those words are about a different bill, this call has the wrong items or quantities: use "
                        "the exact item and quantity the owner said for this buyer. Otherwise preserve each stated "
                        "amount in record_bill, with payments entries containing method, amount and source quote. "
                        "Unknown amounts stay null; never default this to cash. If unclear use ask_clarification."}, []
    risks = []
    for mode in provided:
        quote = quotes.get(mode, "")
        if mode not in spoken or not quote or not quote_in_source(quote, source) or not has_mode(quote, mode):
            # the owner's own word for it, as the example: a fixed example once got copied back as the quote
            said = re.search(r"(?<!\w)(?:" + PAYMENT_WORDS[mode] + r")(?!\w)", bill, re.IGNORECASE)
            example = f"here “{said.group()}”" if said else "a few words they actually said"
            return {"status": "invalid_tool_call", "reason": "payment_evidence_missing",
                    "next": f"For {mode}, quote must be the owner's own words for this payment, copied exactly from their "
                            f"messages: {example}. Give amount only if the owner said one; amount=null means the rest of "
                            "the bill, priced from the shop's records. Never ask the owner for an item's price."}, []
        numbers = re.findall(r"[+-]?\d+(?:\.\d+)?", quote)
        if numbers:
            if arguments[mode] == "rest" or len(numbers) != 1 or paise(numbers[0]) != paise(arguments[mode]):
                return {"status": "invalid_tool_call", "reason": "payment_quote_mismatch",
                        "next": "Payment quote must contain exactly the stated amount and method. Do not quote the whole bill or change its numbers. Unknown remainder must remain unallocated."}, []
        elif arguments[mode] != "rest":  # no amount said: the bill's total from the shop's prices, nothing misheard
            risks.append("भुगतान की रकम शब्दों में या बिना स्पष्ट अंक के है")
    return None, risks
