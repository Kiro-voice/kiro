"""Demo data: 20 everyday kirana items (approximate prices), a few customers with udhaar, a few sales today."""

from datetime import timedelta

from store.models import Customer, Item, Sale, StockEntry, UdhaarEntry, now

# (name as spoken, name for the page, unit, price in rupees, stock)
ITEMS = [
    ("पारले-जी", "Parle-G", "पैकेट", 10, 40),
    ("मैगी", "Maggi", "पैकेट", 15, 30),
    ("अमूल बटर", "Amul Butter", "पैकेट", 60, 12),
    ("अमूल दूध", "Amul Milk", "पैकेट", 34, 20),
    ("चीनी", "Sugar", "किलो", 45, 25),
    ("आटा", "Atta", "किलो", 45, 30),
    ("चावल", "Rice", "किलो", 60, 25),
    ("तूर दाल", "Toor Dal", "किलो", 160, 10),
    ("सरसों का तेल", "Mustard Oil", "लीटर", 170, 10),
    ("नमक", "Salt", "पैकेट", 28, 20),
    ("चाय पत्ती", "Tea", "पैकेट", 140, 8),
    ("लाइफबॉय साबुन", "Lifebuoy Soap", "पीस", 35, 15),
    ("सर्फ एक्सेल", "Surf Excel", "पैकेट", 130, 6),
    ("कोलगेट", "Colgate", "पीस", 55, 10),
    ("ब्रेड", "Bread", "पैकेट", 45, 4),
    ("अंडे", "Eggs", "पीस", 7, 60),
    ("बिसलेरी", "Bisleri", "बोतल", 20, 24),
    ("कोका-कोला", "Coca-Cola", "बोतल", 40, 12),
    ("लेज़", "Lay's", "पैकेट", 20, 25),
    ("हल्दी", "Turmeric", "पैकेट", 30, 3),
]

CUSTOMERS = ["शर्मा जी", "गुप्ता जी", "वर्मा जी", "रमेश", "सुनीता दीदी"]

# (customer, "given" or "paid", amount, days ago)
UDHAAR = [
    ("शर्मा जी", "given", 500, 6),
    ("शर्मा जी", "paid", 200, 2),
    ("गुप्ता जी", "given", 350, 4),
    ("रमेश", "given", 120, 1),
    ("सुनीता दीदी", "given", 800, 9),
    ("सुनीता दीदी", "paid", 800, 3),
]

# (item, quantity, hours ago) — sold earlier today
SALES_TODAY = [("पारले-जी", 3, 3), ("अमूल बटर", 1, 2), ("चीनी", 2, 1)]


def add_demo_data(session):
    items = {name: Item(name=name, name_en=en, unit=unit, price=price, stock=stock, created_at=now() - timedelta(days=30))
             for name, en, unit, price, stock in ITEMS}
    customers = {name: Customer(name=name, created_at=now() - timedelta(days=30)) for name in CUSTOMERS}
    session.add_all([*items.values(), *customers.values()])
    for item in items.values():  # the opening stock, as one delivery a month ago
        session.add(StockEntry(item=item, quantity=item.stock, created_at=now() - timedelta(days=30)))
    balances = {}
    for name, kind, amount, days in UDHAAR:  # each customer's entries are listed oldest first
        balances[name] = balances.get(name, 0) + (amount if kind == "given" else -amount)
        session.add(UdhaarEntry(customer=customers[name], customer_name=name, kind=kind, amount=amount,
                                balance_after=balances[name], created_at=now() - timedelta(days=days)))
    for name, balance in balances.items():
        customers[name].udhaar_balance = balance
    for name, quantity, hours in SALES_TODAY:
        item = items[name]
        item.stock -= quantity
        session.add(Sale(item=item, quantity=quantity, price_each=item.price, created_at=now() - timedelta(hours=hours)))
