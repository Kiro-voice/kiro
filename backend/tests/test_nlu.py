import pytest

from kiro.db.seed import CUSTOMERS, PRODUCTS
from kiro.nlu.matcher import Candidate, match
from kiro.nlu.normalizer import normalize, yes_no
from kiro.nlu.quality import assess
from kiro.nlu.turn import is_complete

P = [Candidate(p[0], p[1], tuple(p[4])) for p in PRODUCTS]
C = [Candidate(c[0], c[1], tuple(c[2])) for c in CUSTOMERS]


@pytest.mark.parametrize("text,values", [
    ("bees packet Parle-G", [20]),
    ("do sau pachaas rupaye", [250]),
    ("dedh sau", [150]),
    ("dhai kilo", [2.5]),
    ("sawa do kilo", [2.25]),
    ("saadhe teen sau", [350]),
    ("paune do", [1.75]),
    ("teen paav cheeni", [0.75]),
    ("do darjan ande", [24]),
    ("ek hazaar do sau", [1200]),
    ("twenty five rupees", [25]),
    ("one hundred and fifty", [150]),
    ("पंद्रह पैकेट", [15]),
    ("rendu Maggi", [2]),
    ("₹1,200", [1200]),
    ("१५ पैकेट", [15]),
])
def test_number_words(text, values):
    assert [t.value for t in normalize(text).numbers] == values


def test_self_repair_keeps_last_value_and_records_it():
    n = normalize("bees, nahi pandrah packet Maggi")
    assert [t.value for t in n.numbers] == [15]
    assert n.repairs == [(20, 15)]


def test_correction_pattern_is_not_self_repair():
    n = normalize("jo saaman aaya wo 150 ka tha na ki 100 ka")
    assert [t.value for t in n.numbers] == [150, 100]


def test_verb_do_is_not_two():
    assert normalize("rehne do").numbers == []
    assert normalize("de do").numbers == []
    assert [t.value for t in normalize("do Parle-G").numbers] == [2]


def test_number_before_honorific_is_a_name():
    assert normalize("Das babu ne 500 diye").numbers[0].value == 500
    assert len(normalize("Das babu ne 500 diye").numbers) == 1


def test_confusable_flagged():
    assert normalize("teen Maggi").numbers[0].confusable
    assert normalize("fifteen Maggi").numbers[0].confusable
    assert not normalize("do Maggi").numbers[0].confusable


def test_wake_word_stripped():
    n = normalize("Kiro, bees packet Parle-G aaye")
    assert n.had_wake_word and n.tokens[0].value == 20


@pytest.mark.parametrize("q,expected", [("parle ji", "Parle-G"), ("megi", "Maggi"), ("doodh", "Amul Taaza Milk 500ml"),
                                        ("पारले जी", "Parle-G"), ("chai patti", "Tata Tea Gold 250g")])
def test_sound_alike_products(q, expected):
    m = match(q, P)
    assert m.status == "selected" and m.best.name == expected


def test_ambiguous_product_and_customer():
    assert match("amul", P).status == "ambiguous"
    assert match("gupta", C).status == "ambiguous"
    assert match("gupta aunty", C).best.name == "Gupta aunty"


def test_unknown_product():
    assert match("bourbon", P).status == "unknown"


@pytest.mark.parametrize("text,yn", [("haan", "yes"), ("haan ji likh do", "yes"), ("theek hai", "yes"), ("nahi", "no"),
                                     ("nahi, pandrah", None), ("पंद्रह पैकेट पारले जी आए", None), ("हाँ", "yes")])
def test_yes_no(text, yn):
    assert yes_no(normalize(text)) == yn


@pytest.mark.parametrize("text,complete", [("do Parle-G aur", False), ("Gupta ji ke", False), ("do Parle-G aur teen Maggi", True),
                                           ("wo 150 ka tha na ki 100 ka", True), ("haan", True)])
def test_end_of_turn(text, complete):
    assert is_complete(normalize(text)) is complete


def test_quality_gate():
    n = normalize("")
    assert assess("", n, speech_ms=0, snr_db=None, noise_db=None, last_spoken=None, expecting_answer=False, vocab_hit_rate=1).outcome == "silence"
    assert assess("", n, speech_ms=900, snr_db=10, noise_db=-40, last_spoken=None, expecting_answer=False, vocab_hit_rate=1).outcome == "no_words"
    n = normalize("hmm")
    assert assess("hmm", n, speech_ms=300, snr_db=20, noise_db=-50, last_spoken=None, expecting_answer=False, vocab_hit_rate=1).outcome == "filler"
    n = normalize("Ho gaya. Parle-G ab pachaas.")
    assert assess("Ho gaya. Parle-G ab pachaas.", n, speech_ms=900, snr_db=20, noise_db=-50, last_spoken="Ho gaya. Parle-G ab pachaas.",
                  expecting_answer=False, vocab_hit_rate=1).outcome == "echo"
    n = normalize("do Maggi")
    loud = assess("do Maggi", n, speech_ms=900, snr_db=3, noise_db=-20, last_spoken=None, expecting_answer=False, vocab_hit_rate=1)
    quiet = assess("do Maggi", n, speech_ms=900, snr_db=25, noise_db=-55, last_spoken=None, expecting_answer=False, vocab_hit_rate=1)
    assert loud.confidence < quiet.confidence and loud.noisy
