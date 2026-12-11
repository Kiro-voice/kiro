# kiro

A voice assistant that keeps the books for a small Indian kirana shop. The shopkeeper just talks, in Hindi or
Hinglish, and kiro writes it down:

- "Kiro, 20 पैकेट पारले-जी आए" adds 20 to stock
- "2 पैकेट मैगी बेचे" records the sale and updates the stock
- "शर्मा जी को 2 अमूल बटर उधार दिए" records the sale on Sharma ji's udhaar (credit) account
- "कितना अमूल बटर बचा है?", "किस किस का उधार बाकी है?" answers from the records

kiro reads every entry back so mistakes get caught, warns about low stock, and has a dashboard showing stock,
today's sales and pending udhaar, updated live.

Two pages, served by the same app:
- **`/`**: the shop's site, for phones and desktops. A landing page, the voice screen (`/#voice`) and the shop's
  records (`/#dashboard`), in an Indian theme. The mic starts only after a tap.
- **`/dev/`**: the developer console. Every step of the voice pipeline, the agent's routing and tool calls, the
  raw log, voice setup and the full dashboard with memory and the transaction journal.

Both use the same audio client (`web/voice.js`, `web/audio.js`, `web/mic-worklet.js`) and the same backend:
`/settings`, `/listen`, `/dashboard` and `/voice/enroll`. A phone's mic needs HTTPS (or localhost); an HTTP
address on the local network doesn't count as a secure page.

## What we built

**How one sentence flows:** mic → owner extraction → silence detector → optional owner check → Sarvam transcript → wake word "Kiro" → turn detector →
agent (tools + database) → spoken reply, streamed → dashboard updates

### Speech to text
- **Tried:** local Whisper (tiny, base, small; on CPU and the Mac's GPU), Groq's Whisper large-v3-turbo, and Sarvam saaras:v4.
- **Benchmark on our own recordings (9 Hinglish sentences):** Groq Whisper got only 5 of 9 fully right, wrote a
  name wrong ("Dhairya" became "धहरे") and kept switching between Hindi, Urdu and Roman script. Sarvam got all of
  them right and was only about 60 ms slower. Local Whisper did badly on live speech. **We chose Sarvam.**
- **Half a second of silence added before each clip:** without it, Sarvam and Whisper misheard "Kiro" on clips cut
  tightly by the silence detector ("Quero", "Kilo").

### Voice setup and noise reduction
Click **Set up my voice** on the voice screen, or on the Assistant tab of `/dev/`. In a quiet place, read the suggested sentences naturally
for about 20 seconds; choose whichever language you normally use. Listen back and save. Kiro needs at least
six seconds of detected speech; the reference stays locally in `data/voice/owner_reference.wav`.

`noise_suppression` picks the cleanup: `auto` uses VoxLock after enrollment and GTCRN before it;
`gtcrn` always uses GTCRN; `browser` always uses browser cleanup. **Delete voice** removes the reference, and a
running session switches to GTCRN on its next chunk of audio; saving a voice switches it back the same way.
Server cleanup happens before Silero VAD. The browser's own processing is off, so kiro's cleanup gets the raw mic;
`browser_echo_cancellation: true` turns the browser's echo cancellation back on (use it, or headphones, before
enrolling a voice, since only VoxLock removes kiro's own voice coming from the speakers).

With VoxLock, `speaker_verification: true` adds a local CAM++ owner check before Sarvam; set it to `false`
to disable it. `speaker_match_threshold` controls the required similarity (higher rejects more).
The check keeps accepted clips intact, uses the current enrollment, and adds no extra audio buffering.
Clips under 1.5 seconds bypass verification; longer clips are checked independently.
VoxLock still processes short clips, but any leaked non-owner speech can pass this bypass.
Singing and heavy overlaps may still be rejected on longer clips.
A clip containing both speakers can pass, so this is a leakage check, not an authentication boundary.

On `/dev/`, the right-side panel shows each processing step. Enable **Audio previews** before listening, then expand
**Audio & model output** to compare input/output audio, transcripts and decisions for the last five speech
clips. Previews stay in the browser; playing one stops listening so it cannot become a new command.

### Wake word "Kiro"
- **Tried:** local and Groq Whisper (inconsistent). **The reliable answer: look for the word in Sarvam's transcript.**
- **"Kiro" alone never sends an empty turn:** kiro waits up to 10 s for the sentence, so the agent is never called
  for nothing.
- **Listening window:** after "Kiro" or a reply, no wake word is needed until `listen_until_silence_seconds` (15 s)
  pass, counted from "Kiro" or the end of kiro's last reply. Speech holds it open while it's heard but doesn't restart
  the count, so a sentence meant for someone else (which gets no reply) doesn't keep kiro listening. The voice screen shows "Waiting for “Kiro”" or "Listening · no “Kiro”
  needed for 12s" with a bar that drains.

### Turn detection: knowing when you've finished talking
- **indic-smart-turn** (Pipecat's Smart Turn model retrained on Indian languages) listens to how the sentence sounds,
  not just to silence. It takes 83–122 ms on the CPU.
- **Sounds finished:** kiro waits 0.4 s more. If you speak again in that time, the turn carries on.
- **Sounds unfinished:** kiro waits up to 10 s for the rest.

### The agent
Sarvam Prism routes each request to sales/payments, inventory, reports or memory. A mixed request can use
several specialists. Requests that have nothing to do with the shop (coding, news, jokes, opinions) get a fixed
reply, "माफ़ कीजिए, इसमें मैं मदद नहीं कर सकती…", with no model call. A sentence heard in the listening window without
"Kiro" or the talk key that's meant for someone else (a customer, a helper, the phone), or that's off topic, gets no
reply at all and isn't kept as dialogue; one that needs any specialist is always handled. In a test of 28 such
sentences, none of the 14 meant for Kiro was ignored, and 8 of the 14 meant for others were.
Off-topic and "not for Kiro" are answers of Prism's routing question, so they cost no extra call, and the general
specialist refuses off-topic requests if Prism lets one through. Each runs `sarvam-105b-conversations` with only its own tools. Reports have no write tools.
Saves are confirmed in a few words made in code ("ठीक है, बिक्री सेव कर दी।"), not by another model call.
The right panel shows routing probabilities, resumed proposals, specialist tools, arguments, results and token usage.

Recent dialogue and saved entry receipts live in memory for `conversation_seconds`
(default 120). Microphone Stop/Start keeps the same browser-tab conversation; restarting the server clears it.
Old tool schemas and full lookup results are not carried into new turns. Current balances are looked up again.
Financial confirmations and undo run in Python without a router or model call. Pending financial proposals survive restarts in SQLite.

Lasting facts, deferred questions and Kiro's reply language are stored in `data/memory/shop_profile.md`,
`open_loops.md` and `preferences.md` as
structured JSON blocks in Markdown. Tools add/update individual records; the model cannot replace arbitrary files.
Writes are atomic. Facts and loops survive restarts; resolving a loop does not approve or save a financial entry.
Memory search uses keywords, with available notes returned for inspection if a name/topic uses another script.
These local files and voice references are ignored by Git and excluded from the Docker image.

Additional tools cover dated sales reports, customer statements, expenses and dated expense totals.
Recent cash/UPI sale payment modes can be corrected without changing quantities or udhaar amounts.
New expenses use integer paise. Existing sale/udhaar tables retain their original numeric representation.
New customers/items need an explicit affirmative follow-up. Financial writes go through `store/transactions.py`:

- One `record_bill` call saves all items, payment allocations, linked udhaar and inventory in one SQLite transaction.
  Amounts are validated in integer paise; missing/excess payments and ambiguous customers never commit.
- Confirmation is required for totals, udhaar or unit prices above ₹2,000, quantities above 10, split payments,
  discounts, price overrides, stock shortages and corrections. Deliveries use the same quantity checks.
  Udhaar and repayments below that save at once. A new udhaar customer is one question: the owner's yes adds them
  and saves the entry. A yes or no answers only what kiro just read back; anything else waiting is asked next.
- More than 5 products: Kiro offers a full readback; the first “haan” repeats the list, the next confirms it.
- Numeric payment allocations require owner quotes (currency fillers and punctuation may differ). A method omitted by the model is rejected;
  words-only/implicit amounts require readback. This does not guarantee correct STT or semantic interpretation.
- Pending proposals expire after 10 minutes (checked on the next interaction). “Ruko” parks them in SQLite;
  nothing is copied to memory files or committed. Changed proposals require a new readback.
- Confirmation applies only after the readback response was sent successfully. Changed ledger/stock invalidates it.
  Requests are deduplicated by conversation, turn and arguments, including across concurrent retries/restarts.
- “Kiro, last entry hata do” undoes the latest automatic save within 2 minutes, restoring its stock effects.
  A journal entry remains. Confirmed or subsequently modified transactions need an explicit correction.

Schema setup adds payment columns without changing old ledger values. Split/discount bill corrections and
advance credit are not supported yet: Kiro asks for clarification instead. SQLite transactions are local;
independent activities handled by different specialists are not one combined atomic transaction.

### Streaming
Each specialist's part is spoken as soon as it is ready, and report answers stream word by word, using Sarvam's
streaming voice. The voice connection opens while the agent works. Intermediate specialist text is not spoken.
Reply lines without words are skipped, and repeated sentences are not spoken twice in one turn.

### Dashboard
On `/dev/`, a live dashboard shows today's sales and how they were paid, pending udhaar, stock with low items highlighted, and
the udhaar history. It updates on its own after every save.
It also shows kiro's memory (reply language, shop facts, open loops), entries waiting for the owner's yes,
expenses, stock deliveries, and a journal of every money or stock request with what happened to it.

## Setup

### Mixed-language input

Sarvam STT uses `language_code="unknown"` and `mode="codemix"`: Indic words stay in native script and English
words stay in Latin script. The agent accepts Hindi, Kannada, Tamil, Bengali and English, including language
changes within a sentence. Saved display names remain in Hindi.

Kiro understands any of these languages, but replies in one language at a time, Hindi until the owner asks for
another by voice: "अब से English में बात करो", "ಇನ್ನು ಮುಂದೆ ಕನ್ನಡದಲ್ಲಿ ಮಾತಾಡು" or "Kiro, talk to me in English". The
memory specialist saves the choice in `data/memory/preferences.md`, so it stays across conversations and restarts,
and speaking another language doesn't change it. The turn that changes it is already answered in the new language.
Kiro's voice speaks Hindi, English, Bengali, Kannada, Tamil, Telugu, Malayalam, Marathi, Gujarati, Punjabi and Odia.

Report answers and general replies are written by the model straight in the chosen language, so they're as fast
as Hindi. Read-backs, confirmations and questions are built in Hindi by code, so the ledger checks stay in one
language; each is translated by the Sarvam model as it comes (about 0.15 s). A model reply that still comes out in
Hindi is translated too. If a translation fails or changes any number, the Hindi is spoken instead.
Plain yes/no answers are understood in Kannada, Tamil and Bengali
too (ಹೌದು, சரி, হ্যাঁ, ಬೇಡ, இல்லை, না).

`store/aliases.py` lists English, Kannada, Tamil and Bengali names for the 20 demo items and 5 customers.
Aliases resolve to existing records without creating duplicates. New shop-specific names need their own aliases;
unknown or equally matching names require clarification. These aliases are not automatic translation.

Run matching and database checks with `python -m unittest discover -s tests -v` after installing dependencies.
Real mixed-language recordings still need validation for transcription and agent tool-call accuracy, especially
amounts, customer names and language changes. The nine-recording benchmark above describes the earlier Hindi setup.

### Run locally

You need [Docker](https://www.docker.com/products/docker-desktop/).

1. Get the code:
   ```
   git clone https://github.com/Kiro-voice/kiro.git
   cd kiro
   ```
2. Add your API keys:
   ```
   cp .env.example .env
   ```
   Then open `.env` and fill in `SARVAM_API_KEY` (needed for voice) and `GROQ_API_KEY` (optional).
3. Start it:
   ```
   docker compose up
   ```
4. Open http://localhost:8000 and tap **Talk to Kiro**, then say "Kiro", or hold the talk button (Space on a
   keyboard) and talk. **Your shop** shows the records. The developer console is at http://localhost:8000/dev/.

Notes:
- The first start takes a few minutes: it installs everything and downloads the speech models. After that it starts quickly.
- After changing the code, run `docker compose up --build` to rebuild.
- Without keys, the page and dashboard still work; voice stays off and the page says which key is missing.
- The shop's data is kept between restarts. To start again from the demo data: `docker compose down -v`.
- The browser needs permission to use the mic, and an internet connection (the page loads its libraries online).

### Agent debugging and financial checks

The router selects independent domains at its configured threshold and uses a separate primary choice when
none qualifies. General replies come from the model without tools; one that claims a save or gives a number the
owner didn't say is replaced by a fixed question.
The first specialist response must call a tool or `ask_clarification`. Balance responses and successful
memory acknowledgements come from actual tool results. Financial confirmation reads the exact stored
proposal; no model-provided confirmation flag can authorize a commit.

Each turn writes request text, routes/probabilities, model proposals, validation, tool arguments/results
and the final answer to `data/logs/agent.jsonl`. Logs rotate at 2 MB with two backups, are local/private,
and exclude audio and API keys. They survive server restarts and are ignored by Git and Docker builds.
Deferred notes store an exact quoted clause from the owner, rather than the entire mixed request.
