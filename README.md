# Kiro — voice bookkeeping for one kirana shop

The shopkeeper speaks; Kiro records stock, sales, udhaar and payments, **reads every entry back**,
**never saves when unsure**, and fixes past entries by voice. Hinglish (default), Hindi, English,
Tamil, Bengali.

```
make install        # uv sync + npm install
make dev            # API on :8000, app on :5173  → open http://localhost:5173 (token: dev-shop-token)
make test           # 86 backend tests + frontend typecheck
make eval           # intent / dialogue / safety / latency gates
make mcp            # Kiro's tools over MCP (stdio, read-only by default)
```

Runs with **zero keys**: SQLite, browser speech recognition, browser voice, no LLM fallback.
Add keys in `.env` (see `.env.example`) to switch on Wispr Flow STT, Sarvam (Indian) TTS, the
Claude fallback router, and Supabase Postgres.

> Browser STT note: Chrome's `webkitSpeechRecognition` sends mic audio to Google's speech
> service. Kiro itself never stores audio (only transcript + confidence). Use Wispr for production.

## Layout

```
backend/kiro/
  nlu/         numbers.py · normalizer.py · matcher.py · parser.py · turn.py · quality.py
  agents/      jev.py (+jev_data) · llm.py · graph.py (LangGraph) · inventory · sales · correction
               · restock · summary · actions.py · fill.py · common.py
  dialogue/    manager.py (session, cards, questions, failures) · counter.py (Counter mode)
  tools/       registry.py (tool defs) · bus.py (allowlists, validation, audit) · mcp_server.py
  speech/      stt.py (Wispr) · tts.py (Sarvam) · audio.py
  db/          schema.py · store.py (append-only ledger) · seed.py
  main.py      FastAPI (contract: docs/API.md) · security.py
backend/evals/ runner.py + cases/{intent,dialogue,safety}.jsonl
backend/tests/ pytest
frontend/src/  audio/ (capture, VAD, voiceprint, WAV, TTS, browser STT) · voice/controller.ts
               · components/ · screens/ · offline/queue.ts (IndexedDB)
supabase/migrations/0001_kiro_init.sql
```

## How the brief maps to the code

| Brief | Where | Notes |
|---|---|---|
| Mic with echo cancellation / noise suppression | `frontend/src/audio/engine.ts` | `getUserMedia` constraints + AudioWorklet |
| VAD with pre-roll, stricter in noise | `audio/vad.ts`, `engine.ts` | 400 ms pre-roll; adaptive noise floor, margin grows with noise |
| End of turn, wait up to 2 s on "do Parle-G aur…" | `nlu/turn.py`, `voice/controller.ts` | server returns `incomplete`, holds text, client listens 2 s then `/turn/flush` |
| Command mode isolates enrolled voice; Counter tags speakers | `audio/voiceprint.ts`, `dialogue/manager.py` | enrolment → mel-band + pitch voiceprint, cosine ≥ 0.85 |
| Wispr STT with language, dictionary, recent turns | `speech/stt.py` | names + aliases as `dictionary_context`, last 4 turns as `conversation` |
| Quality gate (no Wispr confidence) | `nlu/quality.py` | silence / no-words / filler / self-echo (cross-script); SNR, noise, words-per-second, vocab hit rate → confidence |
| Normaliser: bees, dhai, sawa, paav, darjan, self-repair | `nlu/numbers.py`, `nlu/normalizer.py` | 5 languages incl. Devanagari/Tamil/Bengali scripts and digits |
| Entity matching: select / ask top two / unknown | `nlu/matcher.py` | aliases, Indic phonetic key, transliteration, token coverage |
| Replies < 12 words, Indian TTS, barge-in ≥ 500 ms by shopkeeper | `i18n.py`, `speech/tts.py`, `voice/controller.ts` | TTS cache for the 1.5 s budget |
| Card + 4 s countdown, haan/silence saves, nahi cancels, correction edits | `dialogue/manager.py` (`_card_reply`, `_edit_cards`) | |
| One question for missing detail; 8 s → "Check karo" | `agents/fill.py`, `manager.question_timeout` | |
| Questions answered aloud, nothing saved | `agents/sales.py`, `inventory.py`, `restock.py` | |
| Counter mode rules | `dialogue/counter.py` | shopkeeper price/handover triggers; haggled final price; customer-only / TV / no-commerce talk never logs; price-only question + "rehne do" → no sale; high → chime, medium → tray (read when quiet), low → ignore |
| Corrections after save | `agents/correction.py` | scores today's entries on old value, item, customer, type, recency; clear winner amended, else "Kaunsa? 10:42 wala ya 11:05 wala?" |
| Confusables, > ₹2,000, price far from catalogue → big digits + explicit haan | `agents/common.py::risk_flags` | silence never saves these |
| Ambiguous / unknown item, oversell, two actions | `agents/fill.py`, `agents/actions.py` | |
| Failures: say nothing / phir boliye / shor zyada + hold-to-talk / keypad | `manager._failure` | |
| "Kiro, sun mat" / "Kiro, suno" | `agents/graph.py` control node | |
| Offline: queue audio, pending on reconnect | `frontend/src/offline/queue.ts`, manager offline path | replayed turns never auto-save; they land in "Check karo" |
| Jev routes, answer-when-question-pending, LLM for unclear | `agents/jev.py`, `agents/graph.py`, `agents/llm.py` | |
| Specialists call MCP tools | `tools/registry.py` → `tools/bus.py` (agents) and `tools/mcp_server.py` (external) | one tool definition, two transports |
| Append-only entries; stock & khata only via entries | `db/store.py`, `supabase/migrations` | balances are derived (views in Postgres); triggers block updates except active → superseded/voided |
| utterances store text, never audio | `db/schema.py` | no audio column anywhere |

## Agents (LangGraph)

```
START → route (Jev) ─┬ inventory   stock in, stock queries
                     ├ sales       sales, payments, udhaar / sales / price questions
                     ├ correction  amend, undo, "Kaunsa?" answers
                     ├ restock     low-stock list
                     ├ summary     morning briefing
                     └ control     sun mat / suno / rehne do / not understood   → END
```

Jev is a multinomial Naive Bayes over *delexicalised* text (`NUM ITEM aaye`, `CUST ne MONEY RS diye`),
trained at startup from `jev_data.py` (~1 s), classifying in < 1 ms, plus deterministic overrides
(explicit verbs, past-tense repairs → correction). Below `KIRO_JEV_MIN_CONFIDENCE` the turn goes to
Claude (`claude-opus-5-5`, effort `low`, structured output, server-side refusal fallback); its parse
is re-grounded through the same matcher and read back like any other turn.

## Security

- Shop bearer token (constant-time compare), per-IP rate limit, bounded request bodies, WAV validation.
- ToolBus: per-agent allowlists (least privilege), strict pydantic args (extra fields rejected,
  bounded values), every write and every denial audited (`audit_log`, append-only in Postgres).
- Transcripts are untrusted: the LLM gets them as tagged data with no tools; it can only propose a
  parse that still needs read-back + confirmation. Injection cases are in the safety eval.
- MCP clients are read-only unless `KIRO_MCP_ALLOW_WRITES=1`.
- Supabase: RLS by shop membership; the backend uses the service role and scopes by shop itself.

## Evals (`make eval`)

Latest run: intent 100 % (45 held-out utterances, 5 languages) · dialogue 100 % (32 scenarios) ·
safety 100 % (14 must-never-save cases) · NLU+agent latency p50 3.7 ms / p95 8.7 ms (STT/TTS excluded).
Gates: intent ≥ 85 %, dialogue ≥ 90 %, safety 100 %, p95 ≤ 300 ms; report in `evals/reports/latest.json`.
The intent set is small and was used while tuning (paraphrases were added to training, never the
eval sentences themselves), so treat 100 % as optimistic. Grow it with real shop transcripts.

## Supabase

1. `supabase db push` (or run `supabase/migrations/0001_kiro_init.sql` in the SQL editor).
2. Set `DATABASE_URL=postgresql+psycopg://…pooler.supabase.com:6543/postgres` and start the API;
   it seeds the demo shop on first run.

## Known limits of this MVP

- Speaker isolation is a lightweight voiceprint (mel bands + pitch), not a neural speaker model;
  good enough to separate the owner from a TV, weaker between similar voices.
- The end-of-turn "model" is a hand-weighted logistic over trailing-token features.
- Wispr and Sarvam clients follow their public API docs but have not been exercised with real keys
  here; the zero-key browser path is what was tested end to end.
- Browser STT gives no audio-level timing, so the client runs it half-duplex (off while Kiro speaks).
- One shop per deployment (`KIRO_SHOP_ID`), in-memory dialogue session (pending cards/questions are
  lost on restart; saved entries and the tray are not).
