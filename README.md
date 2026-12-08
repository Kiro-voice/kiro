# kiro

A voice assistant that keeps the books for a small Indian kirana shop. The shopkeeper just talks, in Hindi or
Hinglish, and kiro writes it down:

- "Kiro, 20 पैकेट पारले-जी आए" adds 20 to stock
- "2 पैकेट मैगी बेचे" records the sale and updates the stock
- "शर्मा जी को 2 अमूल बटर उधार दिए" records the sale on Sharma ji's udhaar (credit) account
- "कितना अमूल बटर बचा है?", "किस किस का उधार बाकी है?" answers from the records

kiro reads every entry back so mistakes get caught, warns about low stock, and has a dashboard showing stock,
today's sales and pending udhaar, updated live.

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
Click **Set up my voice** on the Assistant tab. In a quiet place, read the suggested sentences naturally
for about 20 seconds; choose whichever language you normally use. Listen back and save. Kiro needs at least
six seconds of detected speech; the reference stays locally in `data/voice/owner_reference.wav`.

`noise_suppression` is the only mode setting: `auto` uses VoxLock after enrollment and GTCRN before it;
`gtcrn` always uses GTCRN; `browser` always uses browser cleanup. Start a new listening session after enrolling.
Server cleanup happens before Silero VAD. Browser echo cancellation stays on in every mode.

With VoxLock, `speaker_verification: true` adds a local CAM++ owner check before Sarvam; set it to `false`
to disable it. `speaker_match_threshold` controls the required similarity (higher rejects more).
The check keeps accepted clips intact, uses the current enrollment, and adds no extra audio buffering.
Clips under 1.5 seconds bypass verification; longer clips are checked independently.
VoxLock still processes short clips, but any leaked non-owner speech can pass this bypass.
Singing and heavy overlaps may still be rejected on longer clips.
A clip containing both speakers can pass, so this is a leakage check, not an authentication boundary.

The right-side panel shows each processing step. Enable **Audio previews** before listening, then expand
**Audio & model output** to compare input/output audio, transcripts and decisions for the last five speech
clips. Previews stay in the browser; playing one stops listening so it cannot become a new command.

### Wake word "Kiro"
- **Tried:** local and Groq Whisper (inconsistent). **The reliable answer: look for the word in Sarvam's transcript.**
- **"Kiro" alone never sends an empty turn:** kiro waits up to 10 s for the sentence, so the agent is never called
  for nothing.

### Turn detection: knowing when you've finished talking
- **indic-smart-turn** (Pipecat's Smart Turn model retrained on Indian languages) listens to how the sentence sounds,
  not just to silence. It takes 83–122 ms on the CPU.
- **Sounds finished:** kiro waits 0.7 s more. If you speak again in that time, the turn carries on.
- **Sounds unfinished:** kiro waits up to 10 s for the rest.

### The agent
- **One LangGraph agent with 13 tools:** stock in, sales (cash, UPI or udhaar), udhaar given and paid back, new
  customers and items, price changes, fixing an entry, and lookups for stock, what to restock, udhaar, and today's
  sales and summary.
- **Checks enforced in code, not just asked for in the prompt.** For example:
  - A new customer or item is created only after the shopkeeper says yes.
  - A sale over ₹2,000, or a large quantity, is saved only after he confirms it.
  - Names match despite spelling differences and "जी" or "भैया", but शर्मा and वर्मा are never mixed up.
- **About half the tokens per save:**
  - After a save, kiro's spoken read-back is built from the saved result in code, instead of a second model call.
  - Older tool results are trimmed in memory, and the model remembers only the last 6 messages.
  - **Result:** a save went from about 5,000–6,000 tokens to about 2,000–2,700.

### Streaming: why it feels fast
- **kiro's reply is spoken sentence by sentence as it's written**, over Sarvam's streaming voice, which connects
  while the agent is still thinking.
- **kiro starts speaking about 1–1.5 s after you stop talking.**
- **Speech safety:**
  - A reply line with nothing to say (like an emoji) is skipped. Sarvam rejected one, which broke a turn.
  - The same sentence is never spoken twice in one turn.

### Dashboard
A live dashboard shows today's sales and how they were paid, pending udhaar, stock with low items highlighted, and
the udhaar history. It updates on its own after every save.

## Setup

### Mixed-language input

Sarvam STT uses `language_code="unknown"` and `mode="codemix"`: Indic words stay in native script and English
words stay in Latin script. The agent accepts Hindi, Kannada, Tamil, Bengali and English, including language
changes within a sentence. Spoken replies and saved display names remain in Hindi for now.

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
4. Open http://localhost:8000. On the **Assistant** tab, click the mic and say "Kiro", or hold Space and talk.
   The **Dashboard** tab shows the shop's records.

Notes:
- The first start takes a few minutes: it installs everything and downloads the speech models. After that it starts quickly.
- After changing the code, run `docker compose up --build` to rebuild.
- Without keys, the page and dashboard still work; voice stays off and the page says which key is missing.
- The shop's data is kept between restarts. To start again from the demo data: `docker compose down -v`.
- The browser needs permission to use the mic, and an internet connection (the page loads its libraries online).
