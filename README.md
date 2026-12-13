# Kiro

**Your shop. Your voice. Kiro keeps all the accounts.**

Kiro is a voice assistant that keeps the books for a kirana shop. The shopkeeper just says what happened, in Hindi,
English or a mix of Indian languages, and Kiro records it, reads back anything risky, and answers questions from the
records.

## The problem

Kirana shop owners and their helpers manage everything themselves: serving customers, stock, sale records and udhaar
balances, in a fast and chaotic environment, with nothing to support them. Entries wait for "later" in a notebook or
in memory, and that causes:

- **Loss in money:** udhaar that's forgotten never comes back.
- **Loss in trust:** a wrong balance means arguing with a loyal customer.
- **Wrong cash flow:** sales, stock and the cash drawer never match.

## What Kiro does

| You say | Kiro does |
|---|---|
| "Kiro, 2 पैकेट मैगी बेचे" | Records the sale and updates the stock |
| "शर्मा जी को 2 अमूल बटर उधार दिए" | Records the sale on Sharma ji's udhaar account |
| "20 पैकेट पारले-जी आए" | Adds the delivery to stock |
| "किस किस का उधार बाकी है?" | Answers from the records |

Built for a busy counter:

- **Say "Kiro" once.** It keeps listening for 15 seconds after each reply, so follow-ups don't need the name.
- **Waits for you to finish.** A turn model hears whether a sentence sounds finished, so a pause isn't cut off.
- **Ignores talk not meant for it.** Customers, helpers and phone calls get silence, not an entry.
- **Only the owner's voice counts.** The owner's voice is isolated and checked.
- **Works in a noisy shop.** Noise is cleaned up before any speech is read.
- **Checks before it saves.** Big amounts, new customers or items and stock corrections are read back and saved only
  when the owner agrees. The last automatic save can be undone.
- **Your language.** It understands mixed Indian languages and replies in the one you choose (11 available, Hindi by
  default): "Kiro, अब से English में बात करो".

## How it works

**AI understands. Code keeps the books.**

1. **On the device:** five small open models clean the audio, isolate and check the owner's voice, detect speech and
   hear when a turn is finished (GTCRN, VoxLock, CAM++, Silero, indic-smart-turn).
2. **Understanding:** Sarvam speech to text, then one Prism call reads each turn in context (which agent should
   handle it, a yes or no to a read-back, undo, or talk not meant for Kiro). Five agents (sales, stock, reports,
   memory, chat) each hold only their own tools.
3. **The books:** plain code is the only thing that writes. Amounts are checked in whole paise against the owner's own
   words, each entry is one SQLite transaction, and every request lands in a journal.

Kiro answers about 1.4 s after you stop talking: 0.9 s of that is a deliberate wait to be sure you've finished.

## Two pages

- **http://localhost:8000** is the shop's site: the pitch, **Talk to Kiro** and **Your shop** (the records).
- **http://localhost:8000/dev/** is the developer console: every step of the voice pipeline, routing and tool calls,
  voice setup, and the full dashboard with memory and the transaction journal.

## Setup

### With Docker (recommended)

You need [Docker](https://www.docker.com/products/docker-desktop/) and a [Sarvam](https://dashboard.sarvam.ai) API key.

```
git clone https://github.com/Kiro-voice/kiro.git
cd kiro
cp .env.example .env      # then add SARVAM_API_KEY (GROQ_API_KEY is optional)
docker compose up
```

Open http://localhost:8000, tap **Talk to Kiro** (or the orb) and say "Kiro", or hold the talk button (Space on a
keyboard) and talk.

- The first start takes a few minutes: it installs everything and downloads the speech models.
- After changing the code: `docker compose up --build`.
- To start again from the demo shop: `docker compose down -v`.
- Without keys the site and dashboard still work; voice stays off and the page says what's missing.

### Without Docker

Python 3.12 or newer, from the project folder:

```
python3.12 -m venv ~/.venvs/kiro && source ~/.venvs/kiro/bin/activate
pip install -r requirements.txt
cp .env.example .env      # add SARVAM_API_KEY
uvicorn server:app --reload
```

The speech models go in `models/`; the `Dockerfile` lists each file and where to download it.

### Before using voice

- **Set up your voice:** **Talk to Kiro → Set up my voice**, in a quiet place, for about 20 seconds. This turns on owner
  voice isolation; the recording stays on your machine (`data/voice/`).
- **Microphone:** the browser needs mic permission, and a phone needs HTTPS (localhost is fine on the same computer).

## Useful commands

| What | Command |
|---|---|
| Run the tests | `python -m unittest discover -s tests` |
| Reset to the demo shop (database, memory notes, reply language), backing up the old data | `scripts/reset.sh` |
| Agent logs | `data/logs/agent.jsonl` |

Settings such as the wake-word window, turn wait, noise cleanup and confirmation limits are in `config.yaml`.
