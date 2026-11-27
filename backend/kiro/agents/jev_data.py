"""Training utterances for Jev, Kiro's intent router.

Written as natural speech; at training time they are normalised, entity-tagged and
delexicalised (ITEM / CUST / NUM / MONEY) so the model learns structure, not brand names.
"""

EXAMPLES: dict[str, list[str]] = {
    "stock_in": [
        "bees packet Parle-G aaye", "10 Maggi aaye hain", "stock mein 5 kilo cheeni jodo", "aaj 2 dabba Surf aaya",
        "Parle-G ke 30 packet aa gaye", "maal aaya 20 Maggi", "12 ande stock mein daalo", "doodh 20 packet aaya",
        "add 10 packets Maggi to stock", "received 24 eggs", "new stock 5 kg rice", "stock in 10 Parle-G",
        "2 darjan ande aaye", "atta ke 4 packet aaye 1000 ka", "saaman aaya 10 Parle-G 80 rupaye ka",
        "पंद्रह पैकेट पारले जी आए", "10 मैगी स्टॉक में जोड़ो", "चीनी 5 किलो आई",
        "Parle-G 20 packet vanthathu", "10 Maggi stock ser", "পারলে জি 20 প্যাকেট এলো", "10 ম্যাগি স্টকে যোগ করো",
        "Bourbon ke 10 packet aaye", "naya maal aaya hai 6 Coke", "supplier se 10 tel aaya", "distributor ne 20 Maggi diye",
        "दो किलो दाल आई", "पांच पैकेट तेल आए", "स्टॉक में बीस अंडे जोड़ो", "delivery aayi 10 bread",
    ],
    "sale": [
        "do Parle-G becha", "teen Maggi diye", "ek atta becha 260 rupaye", "do Parle-G aur ek Maggi becha",
        "Gupta ji ke khaate mein do Parle-G", "5 kilo chawal Sharma ji ke naam likh do", "2 Maggi 28 rupaye UPI",
        "sold 3 Maggi", "2 bread sold cash", "ek doodh diya Ramesh ko udhaar", "50 rupaye ki cheeni becha",
        "Priya didi ko 2 ande aur 1 bread diya", "teen Coke beche paytm se", "1 Surf becha 140 cash",
        "Gupta ji ko ek tel udhaar", "do packet doodh gaya", "ek Lux sabun bika", "4 Maggi bik gaye",
        "दो पारले जी बेचे", "गुप्ता जी के खाते में एक आटा", "rendu Maggi vittom", "Murugan anna kanakku la oru atta",
        "দুটো ম্যাগি বিক্রি", "দাস বাবুর খাতায় এক প্যাকেট দুধ", "chaar ande aur ek bread nakad",
        "ek Parle-G de diya 10 rupaye", "Sharma ji 2 Maggi le gaye likh lo", "Maggi do", "Amul do", "ek Parle-G dena",
        "do packet doodh dena", "Amul dena", "Coke de do", "ek sabun dena", "teen ande do", "ek Parle-G",
        "do Maggi", "5 kilo atta", "ek bread aur ek doodh",
    ],
    "payment": [
        "Gupta ji ne 500 diye", "Sharma ji ne 200 rupaye jama kiye", "Ramesh ne 100 wapas diye",
        "Priya didi ka 300 aaya UPI se", "Gupta ji ne udhaar chukaya 350", "received 500 from Sharma ji",
        "Sharma ji paid 165", "Gupta aunty se 200 mile", "Murugan anna 400 kodutthaar", "Das babu 300 dilen",
        "गुप्ता जी ने 500 दिए", "शर्मा जी ने 200 जमा किए", "Ramesh bhaiya ka payment aaya 250",
        "Gupta ji ne paytm kiya 500", "Sharma ji ka 165 cash mila",
    ],
    "stock_query": [
        "Parle-G kitne bache", "Maggi kitni hai stock mein", "kitna atta bacha hai", "cheeni kitni bachi",
        "how many Parle-G left", "stock of Maggi", "Parle-G ka stock batao", "ande kitne hain",
        "पारले जी कितने बचे", "Maggi evlo irukku", "ম্যাগি কত আছে", "tel bacha hai kya", "चीनी कितनी बची है",
        "तेल कितना है स्टॉक में", "दूध कितने बचे हैं", "atta kitna bacha hai abhi",
    ],
    "udhaar_query": [
        "kis kis ka udhaar baaki", "udhaar kiska kitna hai", "Gupta ji ka kitna baaki hai", "Sharma ji ka khata batao",
        "who owes money", "how much does Gupta ji owe", "total udhaar kitna hai", "kiska paisa baaki hai",
        "किस किस का उधार बाकी", "गुप्ता जी का कितना बाकी", "yaar yaar kadan meedhi", "কার কার ধার বাকি",
        "Ramesh ka hisaab batao",
    ],
    "sales_query": [
        "aaj kitni bikri hui", "aaj ka total kitna", "aaj kitne ka maal becha", "today's sales", "how much did we sell today",
        "aaj ka galla kitna", "आज कितनी बिक्री हुई", "inniku evlo vittom", "আজ কত বিক্রি হল", "aaj kitne bill bane",
    ],
    "price_query": [
        "Parle-G kitne ka hai", "Maggi ka rate kya hai", "atta kitne ka", "what is the price of Coke", "tel ka daam",
        "पारले जी कितने का है", "Maggi evlo", "ম্যাগি কত দাম", "cheeni kya rate", "Surf kitne ka diya",
    ],
    "restock_query": [
        "kya kya khatam ho raha hai", "kya mangwana hai", "low stock batao", "kaunsa maal kam hai", "what should I order",
        "restock list", "क्या क्या मंगवाना है", "enna vaanganum", "কী কী আনতে হবে", "kya kam pad raha hai",
    ],
    "summary_query": [
        "aaj ka hisaab sunao", "summary batao", "kal ka hisaab", "subah ki report", "morning summary", "daily report",
        "आज का हिसाब सुनाओ", "kal kitna hua sab", "সারাংশ বলো", "hisaab kitaab batao", "poora hisaab sunao",
        "dukaan ka hisaab batao", "aaj ka sab hisaab", "पूरा हिसाब बताओ",
    ],
    "correction": [
        "jo saaman aaya wo 150 ka tha na ki 100 ka", "Parle-G 20 nahi 10 tha", "wo to 15 tha", "galat likha 20 nahi 25",
        "Maggi 5 nahi 3 the", "actually 12 the", "Gupta ji wala 200 nahi 250 tha", "atta 260 nahi 250 ka tha",
        "that was 10 not 20", "Parle-G wala galat hai 10 karo", "Sharma ji ne 200 nahi 300 diye the",
        "पारले जी 20 नहीं 10 था", "wo 50 ka tha 40 ka nahi", "pichla wala 5 nahi 6 tha", "doodh 10 se 12 karo",
        "Maggi wali entry galat hai 4 the", "Parle-G 20 se 10 kar do", "Gupta ji ne 200 nahi 300 diye the",
        "Ramesh ne 50 nahi 80 diye the", "doodh 10 nahi 12 aaye the",
    ],
    "undo": [
        "pichla wala hatao", "last wala cancel karo", "galti se likha hata do", "pichli entry hatao", "undo",
        "remove the last entry", "delete last one", "पिछला वाला हटाओ", "pichla wala mitao", "pichla delete karo",
        "kadaisi entry neekku", "শেষেরটা মুছে দাও", "abhi wala hatao", "पिछली वाली हटाओ", "आखिरी एंट्री हटा दो",
        "last entry hata do", "galat entry hatao",
    ],
    "counter_off": [
        "sun mat", "Kiro sun mat", "abhi mat suno", "sunna band karo", "stop listening", "mute", "चुप रहो",
        "abhi mat sunna", "kelkaadhe", "শুনো না",
    ],
    "counter_on": [
        "suno", "Kiro suno", "sunna shuru karo", "start listening", "ab suno", "सुनो", "kelu", "শোনো",
    ],
    "refusal": [
        "rehne do", "nahi chahiye", "baad mein lunga", "chhodo", "mat do", "no thanks", "रहने दो", "vendam", "লাগবে না",
    ],
    "other": [
        "kaise ho", "namaste", "bhaiya ek minute", "haan bolo", "kya haal hai", "TV band karo", "chalo theek hai",
        "hello", "good morning", "aaj garmi bahut hai", "baarish ho rahi hai", "match chal raha hai",
        "beta idhar aao", "phone kahan hai", "dukaan kab band hogi", "main kal aaunga", "kal milte hain",
        "uska phone aaya tha", "wo kal aaya tha", "chai pi lo", "bas aise hi",
    ],
}
