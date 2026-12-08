"""Shared customer resolution: ambiguous names never choose an arbitrary account."""

from sqlalchemy import select
from store.models import Customer
from store.names import SAME_ABOVE, similarity, simplify


def rejected(reason, question, **fields):
    return {"status": "not_saved", "reason": reason, "question": question, **fields}


def customer_matches(session, spoken):
    customers = session.scalars(select(Customer).order_by(Customer.id)).all()
    key = simplify(spoken)
    prefixes = [c for c in customers if key and simplify(c.name).startswith(key)]
    exact = [c for c in customers if similarity(spoken, c.name) == 1]
    if len(prefixes) > 1:
        return prefixes
    if exact:
        return exact
    return list({c.id: c for c in [*prefixes, *[c for c in customers if similarity(spoken, c.name) >= SAME_ABOVE]]}.values())


def customer_error(matches, spoken):
    if not matches:
        return rejected("unknown_customer", f"{spoken} नाम का कोई ग्राहक अभी नहीं है। उन्हें नया ग्राहक जोड़ दूँ?", name=spoken)
    candidates = [{"id": c.id, "name": c.name, "balance": int(c.udhaar_balance) if float(c.udhaar_balance).is_integer() else round(c.udhaar_balance, 2)} for c in matches]
    return rejected("ambiguous_customer", "कौन से ग्राहक? " + " या ".join(
        f"{c['name']}, जिनका {c['balance']} रुपये बकाया है" for c in candidates), candidates=candidates)


def resolve_customer(session, spoken):
    matches = customer_matches(session, spoken)
    return (matches[0], None) if len(matches) == 1 else (None, customer_error(matches, spoken))


