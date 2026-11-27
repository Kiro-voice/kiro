"""Counter mode rules from the brief."""


def hear(kiro, text, who):
    from kiro.dialogue.manager import TurnMeta

    return kiro.handle_text(text, TurnMeta(mode="counter", trigger="counter", speaker=who, final=True))


def sales(kiro):
    return [e for e in kiro.ledger.entries("shop", types=["sale"]) if e["source"] == "counter"]


def test_sale_on_shopkeeper_price(kiro):
    kiro.set_mode("counter")
    assert hear(kiro, "bhaiya do Maggi dena", "other")["status"] == "ignored"
    r = hear(kiro, "ye lo, 28 rupaye", "shopkeeper")
    assert r["status"] == "saved" and r["speak"] is None and r["sound"] == "chime"
    assert sales(kiro)[0]["total"] == 28


def test_final_price_after_haggling(kiro):
    kiro.set_mode("counter")
    hear(kiro, "ek Surf Excel kitne ka", "other")
    hear(kiro, "140 rupaye", "shopkeeper")
    hear(kiro, "130 kar do bhaiya", "other")
    r = hear(kiro, "chalo 135 de do, le lo", "shopkeeper")
    assert r["status"] == "saved"
    assert sales(kiro)[0]["total"] == 135


def test_price_question_then_rehne_do_is_no_sale(kiro):
    kiro.set_mode("counter")
    hear(kiro, "Parle-G kitne ka hai", "other")
    hear(kiro, "dus rupaye", "shopkeeper")
    hear(kiro, "rehne do", "other")
    assert sales(kiro) == []


def test_customer_speech_alone_never_creates(kiro):
    kiro.set_mode("counter")
    hear(kiro, "do Coke de do 80 rupaye, le lo", "other")
    assert sales(kiro) == []


def test_talk_without_commerce_words_discarded(kiro):
    kiro.set_mode("counter")
    r = hear(kiro, "aaj ka match bahut accha tha", "shopkeeper")
    assert r["status"] == "ignored"


def test_sun_mat_pauses_until_suno(kiro):
    kiro.set_mode("counter")
    hear(kiro, "Kiro, sun mat", "shopkeeper")
    hear(kiro, "ek Maggi 14 rupaye, le lo", "shopkeeper")
    assert sales(kiro) == []
    hear(kiro, "Kiro, suno", "shopkeeper")
    hear(kiro, "ek Maggi 14 rupaye, le lo", "shopkeeper")
    assert len(sales(kiro)) == 1


def test_medium_confidence_goes_to_tray_read_when_quiet(kiro):
    kiro.set_mode("counter")
    hear(kiro, "teen tel", "other")
    r = hear(kiro, "le lo 300", "shopkeeper")
    assert sales(kiro) == []
    assert r["speak_when_quiet"] and r["state"]["check_tray"]
