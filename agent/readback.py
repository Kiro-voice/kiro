"""Kiro's spoken read-back after a save, made from the saved result in code instead of a second model call.

Used only when every tool result of the round is a save that went through (see agent/graph.py). Anything else
(questions, not-saved results, lookups) still goes back to the model.
"""

PAY = {"cash": "नकद", "upi": "यूपीआई से"}


def read_back(r: dict) -> str:
    kind = r.get("type")
    if kind == "sale":
        text = sale(r)
    elif kind == "stock_in":
        text = f"{r['quantity']} {r['unit']} {r['item']} स्टॉक में जोड़ दिया, अब {r['stock_now']} {r['unit']} है।"
    elif kind == "udhaar_given":
        text = (f"{r['customer']} के खाते में {r['amount']} रुपये उधार लिख दिया, "
                f"अब उनका बकाया {r['customer_owes_now']} रुपये है।")
    elif kind == "udhaar_paid":
        text = f"{r['customer']} ने {r['amount']} रुपये वापस दिए, अब उनका बकाया {r['customer_owes_now']} रुपये है।"
    elif kind == "price_change":
        text = f"{r['item']} का दाम {r['old_price']} से {r['new_price']} रुपये कर दिया।"
    elif kind == "correction":
        text = correction(r)
    else:
        text = "सेव कर दिया।"
    return " ".join([text] + [alert(a, r) for a in r.get("alerts", [])])


def sale(r: dict) -> str:
    what = f"{r['quantity']} {r['unit']} {r['item']}"
    customer, udhaar, paid = r.get("customer"), r["udhaar_amount"], r["paid_now"]
    if udhaar and not paid:  # the whole sale on udhaar
        return (f"{customer} को {what} उधार में दिया, {r['total']} रुपये। "
                f"अब उनका बकाया {r['customer_owes_now']} रुपये है।")
    if udhaar:  # part of it on udhaar
        return (f"{customer} को {what} बेचा, {r['total']} रुपये: {udhaar} रुपये उधार में, "
                f"{paid} रुपये {PAY[r['payment_mode']]}। अब उनका बकाया {r['customer_owes_now']} रुपये है।")
    if customer:
        return f"{customer} को {what} बेचा, {r['total']} रुपये {PAY[r['payment_mode']]}।"
    return f"{what} बिका, {r['total']} रुपये {PAY[r['payment_mode']]}।"


def correction(r: dict) -> str:
    if "udhaar_kind" in r:
        entry = "उधार एंट्री" if r["udhaar_kind"] == "given" else "वापसी एंट्री"
        if r["removed"]:
            text = f"{r['customer']} की {r['old_amount']} रुपये की {entry} हटा दी।"
        else:
            text = f"{r['customer']} की {entry} {r['old_amount']} से {r['new_amount']} रुपये कर दी।"
        return f"{text} अब उनका बकाया {r['customer_owes_now']} रुपये है।"
    entry = "बिक्री" if r["entry_type"] == "sale" else "स्टॉक एंट्री"
    if r["removed"]:
        text = f"{r['item']} की {r['old_quantity']} {r['unit']} की {entry} हटा दी।"
    else:
        text = f"{r['item']} की {entry} {r['old_quantity']} से {r['new_quantity']} {r['unit']} कर दी।"
    text += f" अब स्टॉक {r['stock_now']} {r['unit']} है।"
    if r.get("customer"):
        text += f" {r['customer']} का बकाया अब {r['customer_owes_now']} रुपये है।"
    return text


def alert(a: str, r: dict) -> str:
    kind = a.split(":")[0]
    if kind == "low_stock":
        return f"{r['item']} सिर्फ़ {r['stock_now']} {r['unit']} बचा है, अगली बार मंगवा लीजिए।"
    if kind == "stock_count_wrong":
        return f"पर स्टॉक में इतना {r['item']} नहीं दिख रहा था, एक बार गिन लीजिए।"
    if kind == "paid_extra":
        return "उन्होंने बकाया से ज़्यादा पैसे दिए हैं।"
    return ""
