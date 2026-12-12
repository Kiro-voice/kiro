"""Kiro's spoken confirmation after a save: a few words, made in code from the saved result.

The owner already said the details; repeating them back makes every entry slow at a busy counter.
Entries that still need a yes are read back in full by store/transactions.py instead.
"""


def read_back(r: dict) -> str:
    if r.get("question"):
        return r["question"]
    if r.get("type") == "confirmation":
        return " ".join(["ठीक है,", *dict.fromkeys(saved(entry) for entry in r["entries"]), r.get("next", "")]).strip()
    return saved(r)


def saved(r: dict) -> str:
    kind = r.get("type")
    if kind in ("bill", "sale"):
        credit = next((entry for entry in r.get("entries", [r]) if entry.get("udhaar_amount")), None)
        counts = [saved(entry) for entry in r.get("entries", []) if entry.get("type") == "stock_count"]
        return " ".join([*counts, f"{credit['customer']} का उधार सेव कर दिया।" if credit else "बिक्री सेव कर दी।"])
    if kind in ("delivery", "stock_in"):
        return "स्टॉक सेव कर दिया।"
    if kind == "udhaar_given":
        return f"{r['customer']} का उधार सेव कर दिया।"
    if kind == "udhaar_paid":
        return f"{r['customer']} की वापसी सेव कर दी।"
    if kind == "price_change":
        return f"{r['item']} का दाम बदल दिया।"
    if kind == "expense":
        return "खर्च सेव कर दिया।"
    if kind in ("correction", "payment_correction"):
        return "सुधार कर दिया।"
    if kind == "stock_count":
        return f"{r['item']} का स्टॉक {r['counted']:g} {r['unit']} लिख दिया।"
    if kind == "new_customer":
        return f"{r['customer']} को जोड़ दिया।"
    if kind == "new_item":
        stock = f", और {r['quantity']:g} {r['unit']} स्टॉक में लिख दिए" if r.get("quantity") else ""
        return f"{r['item']} जोड़ दिया, {r['price']:g} रुपये प्रति {r['unit']}{stock}।"
    return "सेव कर दिया।"
