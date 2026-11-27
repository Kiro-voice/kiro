"""End-to-end dialogue flows from the product brief (Command mode)."""


def stock(kiro, pid):
    return kiro.ledger.stock_map("shop").get(pid, 0.0)


def balance(kiro, cid):
    return kiro.ledger.balances("shop").get(cid, 0.0)


def test_stock_in_readback_then_haan(kiro, say):
    r = say("Kiro, bees packet Parle-G aaye", trigger="wake")
    assert r["status"] == "needs_confirmation"
    assert r["speak"] == "20 Parle-G stock mein jode. Sahi?"
    assert r["cards"][0]["countdown_ms"] == 4000
    assert stock(kiro, "prd_parleg") == 30  # nothing saved before confirmation
    r = say("haan", trigger="followup")
    assert r["status"] == "saved" and r["sound"] == "chime"
    assert r["speak"] == "Ho gaya. Parle-G ab 50."
    assert stock(kiro, "prd_parleg") == 50


def test_silence_saves_low_risk_card(kiro, say):
    r = say("do packet Maggi aaye")
    card = r["cards"][0]
    r = kiro.timeout_card(card["id"])
    assert r["status"] == "saved"
    assert stock(kiro, "prd_maggi") == 22


def test_nahi_cancels(kiro, say):
    say("do packet Maggi aaye")
    r = say("nahi")
    assert r["status"] == "cancelled"
    assert stock(kiro, "prd_maggi") == 20


def test_wake_word_required_when_always_listening(kiro, say):
    r = say("do packet Maggi aaye", trigger="wake")
    assert r["status"] == "ignored"


def test_other_voice_ignored_in_command_mode(kiro, say):
    r = say("Kiro, do packet Maggi aaye", trigger="wake", speaker="other")
    assert r["status"] == "ignored"


def test_correction_during_readback_edits_card(kiro, say):
    say("do packet Maggi aaye")
    r = say("nahi, pandrah")
    assert r["status"] == "needs_confirmation"
    assert r["cards"][0]["lines"][0]["qty"] == 15
    say("haan")
    assert stock(kiro, "prd_maggi") == 35


def test_missing_quantity_asks_one_question(kiro, say):
    r = say("Maggi becha")
    assert r["status"] == "question" and r["speak"] == "Kitne packet?"
    r = say("do", trigger="followup")
    assert r["status"] == "needs_confirmation"
    assert r["cards"][0]["total"] == 28


def test_question_timeout_goes_to_tray(kiro, say):
    say("Maggi becha")
    r = kiro.question_timeout()
    assert r["state"]["pending_question"] is None
    assert len(r["state"]["check_tray"]) == 1


def test_udhaar_sale_and_balance(kiro, say):
    r = say("Gupta ji ke khaate mein ek atta")
    assert r["cards"][0]["payment_mode"] == "udhaar"
    r = say("haan")
    assert r["speak"] == "Ho gaya. Gupta ji ka udhaar 610."
    assert balance(kiro, "cus_guptaji") == 610


def test_ambiguous_customer_asks_between_two(kiro, say):
    r = say("udhaar mein ek bread")
    assert r["speak"] == "Kiske khaate mein?"
    r = say("Gupta")
    assert r["question"]["kind"] == "choose_customer"
    assert {o["label"] for o in r["question"]["options"]} == {"Gupta ji", "Gupta aunty"}
    r = say("aunty")
    assert r["status"] == "needs_confirmation"
    assert r["cards"][0]["customer"]["name"] == "Gupta aunty"


def test_ambiguous_item(kiro, say):
    r = say("Amul do")
    assert r["question"]["kind"] == "choose_product"
    assert r["speak"] == "Amul Butter 100g ya Amul Cheese Slices?"


def test_unknown_item_offered_to_add(kiro, say):
    r = say("Bourbon ke 10 packet aaye")
    assert r["speak"] == "Bourbon naya hai, jod doon?"
    r = say("haan")
    assert r["status"] == "needs_confirmation"
    say("haan")
    pid = next(p["id"] for p in kiro.ledger.products("shop") if p["name"] == "Bourbon")
    assert stock(kiro, pid) == 10


def test_oversell_asks(kiro, say):
    r = say("Lux sabun 5 becha")
    assert r["speak"] == "Stock mein sirf 3 hain, phir bhi likhoon?"
    r = say("nahi")
    assert r["status"] == "cancelled"


def test_confusable_number_needs_explicit_haan(kiro, say):
    r = say("teen Maggi becha")
    card = r["cards"][0]
    assert card["requires_explicit"] and card["countdown_ms"] == 0 and "confusable_number" in card["risk_flags"]
    assert card["big_digits"].startswith("3 × Maggi")
    r = kiro.timeout_card(card["id"])
    assert r["status"] == "ignored"  # silence never saves a risky card
    assert stock(kiro, "prd_maggi") == 20


def test_large_total_needs_explicit_haan(kiro, say):
    r = say("do packet atta aur das kilo dal becha")
    assert "large_total" in r["cards"][0]["risk_flags"]


def test_price_far_from_catalogue(kiro, say):
    r = say("ek Maggi 50 rupaye becha")
    assert "price_deviation" in r["cards"][0]["risk_flags"]


def test_two_actions_one_sentence(kiro, say):
    r = say("20 Parle-G aaye aur 2 Maggi beche")
    assert r["status"] == "needs_confirmation"
    assert {c["kind"] for c in r["cards"]} == {"stock_in", "sale"}
    assert len({c["group_id"] for c in r["cards"]}) == 1
    assert r["speak"].startswith("2 entry")
    kiro.confirm_card(r["cards"][0]["id"])
    assert stock(kiro, "prd_parleg") == 50 and stock(kiro, "prd_maggi") == 18


def test_payment(kiro, say):
    r = say("Sharma ji ne 100 diye")
    assert r["speak"] == "Sharma ji se 100 rupaye mile. Sahi?"
    r = say("haan")
    assert r["speak"] == "Ho gaya. Sharma ji ka baaki 65."


def test_questions_answer_aloud_and_save_nothing(kiro, say):
    before = len(kiro.ledger.entries("shop", include_inactive=True))
    assert say("Kis kis ka udhaar baaki?")["speak"] == "Udhaar baaki: Gupta ji 350 aur Sharma ji 165."
    assert say("Parle-G kitne bache")["speak"] == "Parle-G 30 packet bache hain."
    assert say("Parle-G kitne ka hai")["speak"] == "Parle-G 10 rupaye ka hai."
    assert len(kiro.ledger.entries("shop", include_inactive=True)) == before


def test_correction_after_save_clear_winner(kiro, say):
    say("saaman aaya 10 Parle-G 100 rupaye ka")
    say("haan")
    r = say("Jo saaman aaya wo 150 ka tha na ki 100 ka")
    assert r["status"] == "saved"
    assert r["speak"] == "Parle-G 100 se 150 kiya."
    rows = kiro.ledger.entries("shop", types=["stock_in"], include_inactive=True)
    superseded = [e for e in rows if e["status"] == "superseded"]
    active = [e for e in rows if e["status"] == "active" and e["amends_entry_id"]]
    assert len(superseded) == 1 and active[0]["amends_entry_id"] == superseded[0]["id"]
    assert active[0]["total"] == 150
    assert stock(kiro, "prd_parleg") == 40  # quantity unchanged, only the amount


def test_correction_quantity_recomputes_stock(kiro, say):
    say("20 Parle-G becha")
    say("haan")
    assert stock(kiro, "prd_parleg") == 10
    r = say("Parle-G 20 nahi 10 tha")
    assert r["speak"] == "Parle-G 20 se 10 kiya."
    assert stock(kiro, "prd_parleg") == 20


def test_correction_ambiguous_asks_which(kiro, say):
    say("2 Maggi becha"); say("haan")
    say("2 bread becha"); say("haan")
    r = say("wo to 3 tha")
    assert r["question"]["kind"] == "choose_entry"
    r = kiro.answer_question(r["question"]["options"][1]["id"])
    assert r["status"] == "saved"


def test_undo_last(kiro, say):
    say("2 Maggi becha"); say("haan")
    r = say("pichla wala hatao")
    assert r["status"] == "saved" and r["speak"].startswith("Hata diya")
    assert stock(kiro, "prd_maggi") == 20
    rows = kiro.ledger.entries("shop", include_inactive=True)
    assert any(e["type"] == "void" for e in rows)
    assert any(e["status"] == "voided" for e in rows)


def test_incomplete_turn_is_held_and_joined(kiro, say):
    r = say("do Parle-G aur", final=False)
    assert r["status"] == "incomplete"
    r = say("ek Maggi becha", final=False)
    assert r["status"] == "needs_confirmation"
    assert len(r["cards"][0]["lines"]) == 2


def test_two_failures_offer_keypad(kiro, say):
    assert say("asdkj qwe")["fallback"] == "none"
    assert say("blah blah")["fallback"] == "keypad"


def test_noisy_turns_suggest_hold_to_talk(kiro, say):
    r1 = say("", speech_ms=900, snr_db=3, noise_db=-20)
    assert r1["speak"] == "Kuch samajh nahi aaya, phir boliye?"
    r2 = say("", speech_ms=900, snr_db=3, noise_db=-20)
    assert r2["fallback"] == "hold_to_talk" and r2["speak"].startswith("Shor zyada")


def test_silence_says_nothing(kiro, say):
    r = say("", speech_ms=0)
    assert r["status"] == "ignored" and r["speak"] is None


def test_offline_turns_go_to_tray(kiro, say):
    r = say("do Maggi becha", trigger="offline", offline_queued=True)
    assert r["speak"] is None
    assert len(r["state"]["check_tray"]) == 1
    assert stock(kiro, "prd_maggi") == 20
    kiro.approve_check(r["state"]["check_tray"][0]["id"])
    assert stock(kiro, "prd_maggi") == 18


def test_manual_keypad_still_reads_back(kiro):
    r = kiro.manual({"action": "sale", "product_id": "prd_maggi", "qty": 2, "payment_mode": "upi"})
    assert r["status"] == "needs_confirmation" and r["cards"][0]["payment_mode"] == "upi"


def test_languages(kiro, say):
    kiro.ledger.update_shop("shop", language="hindi")
    r = say("पंद्रह पैकेट पारले जी आए")
    assert r["speak"] == "15 Parle-G स्टॉक में जोड़े। सही?"
    kiro.ledger.update_shop("shop", language="english")
    r = say("yes")
    assert r["speak"] == "Done. Parle-G now 45."
    kiro.ledger.update_shop("shop", language="tamil")
    assert say("Maggi evlo irukku")["speak"] == "Maggi 20 பாக்கெட் உள்ளது."
