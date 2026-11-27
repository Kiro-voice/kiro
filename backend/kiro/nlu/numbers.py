"""Number words, fractions and units for Hinglish/Hindi/English/Tamil/Bengali.

Handles compositions such as "do sau pachaas" (250), "dedh sau" (150), "sawa do" (2.25),
"saadhe teen sau" (350), "paune do" (1.75), "twenty five", "ek hazaar do sau".
"""

from __future__ import annotations

import re
import unicodedata

# ---------------------------------------------------------------- base words
_HI_1_100 = """
ek 1|do 2|teen 3|tin 3|char 4|chaar 4|chār 4|paanch 5|panch 5|paach 5|chhe 6|chhah 6|chah 6|che 6|chhey 6|
saat 7|sat 7|aath 8|aat 8|nau 9|nao 9|das 10|dus 10|gyarah 11|gyaarah 11|giyara 11|barah 12|baarah 12|bara 12|
terah 13|tera 13|chaudah 14|chauda 14|pandrah 15|pandra 15|pandhra 15|solah 16|sola 16|satrah 17|satra 17|
atharah 18|athara 18|unnis 19|unees 19|unnees 19|bees 20|bis 20|ikkis 21|ikkees 21|baais 22|bais 22|
teis 23|tees3 23|chaubis 24|chaubees 24|pachis 25|pachees 25|pachchis 25|chhabbis 26|chabbis 26|sattais 27|
sattaees 27|attais 28|athais 28|untis 29|untees 29|tees 30|tis 30|ikattis 31|ikatees 31|battis 32|batees 32|
taintis 33|tentis 33|chautis 34|chauntees 34|paintis 35|pentis 35|chhattis 36|chattis 36|saintis 37|
artis 38|adtis 38|untalis 39|chalis 40|chaalis 40|chalees 40|iktalis 41|bayalis 42|byalis 42|taintalis 43|
chauvalis 44|chawalis 44|paintalis 45|pentalis 45|chhiyalis 46|saintalis 47|artalis 48|adtalis 48|unchas 49|
pachaas 50|pachas 50|pachaas 50|ikyavan 51|baavan 52|bavan 52|tirpan 53|chauvan 54|pachpan 55|chhappan 56|
sattavan 57|athavan 58|unsath 59|saath 60|sath 60|iksath 61|baasath 62|tirsath 63|chausath 64|painsath 65|
chhiyasath 66|sarsath 67|adsath 68|unhattar 69|sattar 70|ikhattar 71|bahattar 72|tihattar 73|chauhattar 74|
pachhattar 75|chhihattar 76|sathattar 77|athattar 78|unasi 79|assi 80|ikyasi 81|bayasi 82|tirasi 83|
chaurasi 84|pachasi 85|chhiyasi 86|sattasi 87|athasi 88|navasi 89|nabbe 90|nabbay 90|ikyanave 91|
baanave 92|tiranave 93|chauranave 94|pachanave 95|chhiyanave 96|sattanave 97|anthanave 98|ninyanave 99|
"""
_DEVANAGARI = """
एक 1|दो 2|तीन 3|चार 4|पांच 5|पाँच 5|छह 6|छः 6|सात 7|आठ 8|नौ 9|दस 10|ग्यारह 11|बारह 12|तेरह 13|चौदह 14|
पंद्रह 15|पन्द्रह 15|सोलह 16|सत्रह 17|अठारह 18|उन्नीस 19|बीस 20|इक्कीस 21|बाईस 22|तेईस 23|चौबीस 24|पच्चीस 25|
छब्बीस 26|सत्ताईस 27|अट्ठाईस 28|उनतीस 29|तीस 30|पैंतीस 35|चालीस 40|पैंतालीस 45|पचास 50|पचपन 55|साठ 60|
पैंसठ 65|सत्तर 70|पचहत्तर 75|अस्सी 80|नब्बे 90|
"""
_EN = """
zero 0|one 1|two 2|three 3|four 4|five 5|six 6|seven 7|eight 8|nine 9|ten 10|eleven 11|twelve 12|thirteen 13|
fourteen 14|fifteen 15|sixteen 16|seventeen 17|eighteen 18|nineteen 19|twenty 20|thirty 30|forty 40|fourty 40|
fifty 50|sixty 60|seventy 70|eighty 80|ninety 90|
"""
_TA = """
onnu 1|ondru 1|rendu 2|irandu 2|moonu 3|munu 3|naalu 4|nalu 4|anju 5|aindhu 5|aaru 6|ezhu 7|elu 7|ettu 8|
onbadhu 9|ombodhu 9|pathu 10|padhu 10|irupathu 20|iruvathu 20|muppathu 30|naarpathu 40|aimbathu 50|
ambadhu 50|arupathu 60|ezhupathu 70|enbathu 80|thonnooru 90|
ஒன்று 1|ஒண்ணு 1|இரண்டு 2|ரெண்டு 2|மூன்று 3|மூணு 3|நான்கு 4|நாலு 4|ஐந்து 5|அஞ்சு 5|ஆறு 6|ஏழு 7|எட்டு 8|
ஒன்பது 9|பத்து 10|இருபது 20|முப்பது 30|நாற்பது 40|ஐம்பது 50|அறுபது 60|எழுபது 70|எண்பது 80|தொண்ணூறு 90|
"""
_BN = """
dui 2|chhoy 6|choy 6|aat 8|noy 9|dosh 10|egaro 11|baro 12|tero 13|choddo 14|ponero 15|kuri 20|tirish 30|
chollish 40|ponchash 50|panchash 50|shaat 60|shottor 70|ashi 80|nobboi 90|
এক 1|দুই 2|তিন 3|চার 4|পাঁচ 5|ছয় 6|ছয় 6|সাত 7|আট 8|নয় 9|দশ 10|এগারো 11|বারো 12|পনেরো 15|কুড়ি 20|বিশ 20|
তিরিশ 30|চল্লিশ 40|পঞ্চাশ 50|ষাট 60|সত্তর 70|আশি 80|নব্বই 90|
"""


def _table(*blocks: str) -> dict[str, float]:
    out: dict[str, float] = {}
    for block in blocks:
        for pair in block.replace("\n", "").split("|"):
            pair = pair.strip()
            if not pair:
                continue
            word, val = pair.rsplit(" ", 1)
            if word.endswith("3"):  # disambiguation marker in the table, not a real spelling
                continue
            out.setdefault(word, float(val))
    return out


SMALL: dict[str, float] = _table(_HI_1_100, _DEVANAGARI, _EN, _TA, _BN)

MULTIPLIERS: dict[str, float] = {
    "sau": 100, "hundred": 100, "सौ": 100, "nooru": 100, "நூறு": 100,
    "sho": 100, "eksho": 100, "একশো": 100, "শো": 100,
    "hazaar": 1000, "hazar": 1000, "hajar": 1000, "thousand": 1000, "हज़ार": 1000, "हजार": 1000,
    "aayiram": 1000, "ஆயிரம்": 1000, "হাজার": 1000,
    "lakh": 100000, "lac": 100000, "लाख": 100000,
}

# words that *are* a complete value on their own
WHOLE: dict[str, float] = {
    "dedh": 1.5, "derh": 1.5, "डेढ़": 1.5, "dhai": 2.5, "dhaai": 2.5, "adhai": 2.5, "ढाई": 2.5,
    "aadha": 0.5, "adha": 0.5, "aadhi": 0.5, "half": 0.5, "आधा": 0.5, "aadhe": 0.5, "ardha": 0.5,
    "a": 1.0,  # only used before "dozen"/"hundred" ("a dozen")
}
# prefixes that modify the following number
FRACTION_PREFIX: dict[str, float] = {
    "sawa": 0.25, "savva": 0.25, "sava": 0.25, "सवा": 0.25,
    "saadhe": 0.5, "sadhe": 0.5, "saade": 0.5, "साढ़े": 0.5,
    "paune": -0.25, "pone": -0.25, "पौने": -0.25,
}

# Words whose sound is easy to confuse with another number word: digits shown large, explicit "haan".
CONFUSABLE = {
    "saat", "sat", "saath", "sath", "teen", "tin", "tees", "tis", "fifteen", "fifty", "thirteen", "thirty",
    "fourteen", "forty", "fourty", "sixteen", "sixty", "seventeen", "seventy", "eighteen", "eighty",
    "nineteen", "ninety", "pachis", "pachees", "pachas", "pachaas", "chalis", "chhe", "che",
    "सात", "साठ", "तीन", "तीस", "পাঁচ", "পঞ্চাশ",
}

HONORIFICS = {"ji", "jee", "babu", "da", "dada", "bhaiya", "bhai", "didi", "di", "aunty", "uncle", "sahab", "saab", "anna", "akka", "boudi", "kaka"}

_DIGIT_TRANS = str.maketrans("०१२३४५६७८९০১২৩৪৫৬৭৮৯௦௧௨௩௪௫௬௭௮௯", "012345678901234567890123456789")
_NUMERIC_RE = re.compile(r"^(?:₹|rs\.?)?(\d{1,3}(?:,\d{2,3})+|\d+)(?:\.(\d+))?(?:/-)?(rs|₹|/-)?$")


def canonical(word: str) -> str:
    return unicodedata.normalize("NFC", word.lower().strip(".,!?।;:\"'()"))


def numeric_value(word: str) -> float | None:
    """'20', '1,200', '₹150', '2.5', '१५' → float."""
    w = canonical(word).translate(_DIGIT_TRANS)
    m = _NUMERIC_RE.match(w)
    if not m:
        return None
    whole = m.group(1).replace(",", "")
    return float(f"{whole}.{m.group(2)}") if m.group(2) else float(whole)


def word_value(word: str) -> float | None:
    w = canonical(word)
    if w in SMALL:
        return SMALL[w]
    return numeric_value(w)


def parse_number_at(tokens: list[str], i: int) -> tuple[float, int, bool, bool] | None:
    """Try to read a number starting at tokens[i].

    Returns (value, tokens_consumed, confusable, was_spoken_word) or None.
    """
    n = len(tokens)
    if i >= n:
        return None
    words = [canonical(t) for t in tokens]
    j = i
    frac = 0.0
    spoken = False
    confusable = False
    if words[i] in FRACTION_PREFIX and i + 1 < n and (word_value(words[i + 1]) is not None or words[i + 1] in MULTIPLIERS):
        frac = FRACTION_PREFIX[words[i]]
        j += 1
        spoken = True

    total = 0.0        # completed thousands/lakhs
    current = 0.0      # value below the last big multiplier
    consumed = 0
    last_en_tens = False
    while j < n:
        w = words[j]
        nxt = words[j + 1] if j + 1 < n else ""
        if w in ("and", "aur") and consumed and words[j - 1] in MULTIPLIERS and word_value(nxt) is not None:
            j += 1  # "one hundred and fifty"
            continue
        if w in WHOLE:
            if consumed or (w == "a" and nxt not in MULTIPLIERS and UNITS.get(nxt, ("", 0))[1] != 12):
                break
            current = WHOLE[w]
            consumed += 1
            spoken = True
            j += 1
            continue
        if w in MULTIPLIERS:
            mult = MULTIPLIERS[w]
            base = current if current else 1.0
            if frac:
                base += frac
                frac = 0.0
            if mult >= 1000:
                total += base * mult
                current = 0.0
            else:
                current = base * mult
            consumed += 1
            spoken = True
            confusable = confusable or w in CONFUSABLE
            last_en_tens = False
            j += 1
            continue
        v = word_value(w)
        if v is None:
            break
        is_word = w in SMALL
        if consumed:
            ok = (
                (last_en_tens and is_word and v < 10)                       # twenty five
                or (current >= 100 and current % 100 == 0 and v < 100)        # do sau pachaas
                or (current == 0 and total > 0 and v < 1000)                  # ek hazaar do sau
            )
            if not ok:
                break
        elif is_word and nxt in HONORIFICS:
            return None  # "Das babu", "Saat bhai" are names
        current += v
        spoken = spoken or is_word
        confusable = confusable or w in CONFUSABLE
        last_en_tens = is_word and w.isascii() and v in (20, 30, 40, 50, 60, 70, 80, 90) and w.endswith("ty")
        consumed += 1
        j += 1
    if not consumed:
        return None
    value = total + current + frac
    return value, j - i, confusable, spoken


# ---------------------------------------------------------------------- units
UNITS: dict[str, tuple[str, float]] = {
    # word: (canonical unit, multiplier into that unit)
    "packet": ("packet", 1), "packets": ("packet", 1), "pkt": ("packet", 1), "paket": ("packet", 1),
    "pack": ("packet", 1), "पैकेट": ("packet", 1), "பாக்கெட்": ("packet", 1), "প্যাকেট": ("packet", 1),
    "dabba": ("packet", 1), "dabbe": ("packet", 1), "box": ("packet", 1), "boxes": ("packet", 1),
    "kilo": ("kg", 1), "kg": ("kg", 1), "kgs": ("kg", 1), "kilogram": ("kg", 1), "किलो": ("kg", 1),
    "கிலோ": ("kg", 1), "কেজি": ("kg", 1),
    "gram": ("kg", 0.001), "grams": ("kg", 0.001), "gm": ("kg", 0.001), "ग्राम": ("kg", 0.001),
    "paav": ("kg", 0.25), "pav": ("kg", 0.25), "pao": ("kg", 0.25), "पाव": ("kg", 0.25),
    "litre": ("litre", 1), "liter": ("litre", 1), "ltr": ("litre", 1), "लीटर": ("litre", 1),
    "piece": ("piece", 1), "pieces": ("piece", 1), "pc": ("piece", 1), "pcs": ("piece", 1), "nag": ("piece", 1),
    "peace": ("piece", 1), "पीस": ("piece", 1), "bottle": ("piece", 1), "bottles": ("piece", 1),
    "darjan": ("piece", 12), "dozen": ("piece", 12), "dazan": ("piece", 12), "दर्जन": ("piece", 12),
    "டஜன்": ("piece", 12), "ডজন": ("piece", 12),
}

MONEY_WORDS = {
    "rupaye", "rupaiye", "rupay", "rupees", "rupee", "rupiya", "rupya", "rs", "rs.", "₹", "रुपये", "रुपए", "रुपया",
    "ரூபாய்", "ரூ", "taka", "টাকা", "rupiye", "bucks",
}
# "100 ka", "50 ke", "20 wala" - price-ish postpositions (unit vs total decided by the parser)
PRICE_POSTPOSITIONS = {"ka", "ke", "ki", "wala", "wale", "waala", "waale", "wali", "का", "के", "की", "वाला", "वाले", "each", "per", "ki-rate", "rate"}
