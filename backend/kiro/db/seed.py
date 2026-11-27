"""Demo catalogue for one kirana shop. `uv run kiro-seed` (re)creates it."""

from __future__ import annotations

from datetime import timedelta

from ..config import settings
from .store import Ledger, LineSpec, day_start

PRODUCTS = [
    # id, name, unit, price, aliases, threshold, opening stock
    ("prd_parleg", "Parle-G", "packet", 10, ["parle g", "parle ji", "parleji", "parle", "पारले जी", "பார்லே ஜி", "পার্লে জি"], 10, 30),
    ("prd_maggi", "Maggi", "packet", 14, ["maggi noodles", "megi", "मैगी", "மேகி", "ম্যাগি"], 10, 24),
    ("prd_amulbutter", "Amul Butter 100g", "piece", 56, ["amul butter", "butter", "makhan", "मक्खन"], 4, 6),
    ("prd_amulcheese", "Amul Cheese Slices", "packet", 145, ["amul cheese", "cheese", "cheez"], 3, 4),
    ("prd_amulmilk", "Amul Taaza Milk 500ml", "packet", 27, ["doodh", "milk", "amul milk", "taaza", "दूध", "பால்", "দুধ"], 10, 20),
    ("prd_sugar", "Cheeni", "kg", 45, ["sugar", "chini", "cheeni", "शक्कर", "चीनी", "சர்க்கரை", "চিনি"], 5, 15),
    ("prd_atta", "Aashirvaad Atta 5kg", "packet", 260, ["atta", "aata", "aashirvaad", "ashirwad", "आटा", "ஆட்டா", "আটা"], 3, 8),
    ("prd_rice", "Chawal", "kg", 60, ["rice", "chawal", "basmati", "चावल", "அரிசி", "চাল"], 10, 25),
    ("prd_toordal", "Toor Dal", "kg", 150, ["arhar", "arhar dal", "toor", "tuvar", "dal", "दाल", "பருப்பு", "ডাল"], 5, 10),
    ("prd_salt", "Tata Namak", "packet", 28, ["namak", "salt", "tata salt", "नमक", "உப்பு", "লবণ"], 5, 12),
    ("prd_oil", "Fortune Oil 1L", "packet", 165, ["oil", "tel", "fortune", "sarson tel", "तेल", "எண்ணெய்", "তেল"], 4, 9),
    ("prd_eggs", "Ande", "piece", 7, ["egg", "eggs", "anda", "ande", "अंडे", "முட்டை", "ডিম"], 12, 60),
    ("prd_bread", "Bread", "packet", 45, ["double roti", "pav bread", "bread", "ब्रेड", "ரொட்டி", "পাউরুটি"], 4, 6),
    ("prd_surf", "Surf Excel 1kg", "packet", 140, ["surf", "surf excel", "sarf"], 3, 5),
    ("prd_lux", "Lux Sabun", "piece", 38, ["lux", "sabun", "soap", "साबुन", "சோப்பு", "সাবান"], 5, 3),
    ("prd_coke", "Coca-Cola 750ml", "piece", 40, ["coke", "coca cola", "cold drink", "thanda"], 6, 12),
    ("prd_tea", "Tata Tea Gold 250g", "packet", 150, ["chai patti", "tea", "chai", "tata tea", "चाय", "தேநீர்", "চা"], 3, 4),
]

CUSTOMERS = [
    ("cus_guptaji", "Gupta ji", ["gupta ji", "guptaji", "गुप्ता जी"]),
    ("cus_guptaaunty", "Gupta aunty", ["gupta aunty", "guptain", "गुप्ता आंटी"]),
    ("cus_sharma", "Sharma ji", ["sharma", "sharmaji", "शर्मा जी"]),
    ("cus_ramesh", "Ramesh bhaiya", ["ramesh", "ramesh bhai", "रमेश"]),
    ("cus_priya", "Priya didi", ["priya", "priya di", "प्रिया"]),
    ("cus_murugan", "Murugan anna", ["murugan", "முருகன்"]),
    ("cus_das", "Das babu", ["das", "das da", "দাস"]),
]


def seed(ledger: Ledger, shop_id: str = settings.shop_id, language: str = "hinglish", with_history: bool = True) -> None:
    ledger.create_all()
    ledger.ensure_shop(shop_id, "Sharma General Store", language)
    if ledger.products(shop_id):
        return
    for pid, name, unit, price, aliases, threshold, _ in PRODUCTS:
        ledger.add_product(shop_id, name, unit, price, aliases, threshold, product_id=pid)
    for cid, name, aliases in CUSTOMERS:
        ledger.add_customer(shop_id, name, aliases, customer_id=cid)
    opening = [LineSpec(pid, qty, 0) for pid, *_rest, qty in PRODUCTS if qty > 0]
    yesterday = day_start(1) + timedelta(hours=3)
    ledger.record_entry(shop_id, "opening", opening, source="manual", created_at=yesterday)
    if with_history:
        ledger.record_entry(
            shop_id, "sale", [LineSpec("prd_atta", 1, 260), LineSpec("prd_sugar", 2, 45)],
            customer_id="cus_guptaji", payment_mode="udhaar", source="manual",
            created_at=yesterday + timedelta(hours=5),
        )
        ledger.record_entry(
            shop_id, "sale", [LineSpec("prd_oil", 1, 165)], customer_id="cus_sharma",
            payment_mode="udhaar", source="manual", created_at=yesterday + timedelta(hours=6),
        )
        ledger.record_entry(
            shop_id, "sale", [LineSpec("prd_maggi", 4, 14), LineSpec("prd_coke", 2, 40)],
            payment_mode="cash", source="manual", created_at=yesterday + timedelta(hours=7),
        )


def main() -> None:
    import os
    from pathlib import Path

    url = settings.database_url
    if url.startswith("sqlite:///"):
        path = Path(url.removeprefix("sqlite:///"))
        if path.exists() and os.environ.get("KIRO_RESEED", "1") == "1":
            path.unlink()
    ledger = Ledger(url)
    seed(ledger)
    print(f"Seeded {len(PRODUCTS)} products, {len(CUSTOMERS)} customers into {url}")


if __name__ == "__main__":
    main()
