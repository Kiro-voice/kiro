# Kiro HTTP API (contract between `frontend/` and `backend/`)

Base path `/api`. Vite dev server proxies `/api` → `http://localhost:8000`.

Auth: every request sends `Authorization: Bearer <shop token>` (dev default `dev-shop-token`,
configurable in Settings, stored in localStorage `kiro.token`). SSE uses `?token=` because
EventSource cannot set headers. 401 → show token prompt.

## Types (TypeScript notation)

```ts
type Lang = "hinglish" | "hindi" | "english" | "tamil" | "bengali";
type Mode = "command" | "counter";
type Speaker = "shopkeeper" | "other" | "unknown";
type Trigger = "wake" | "tap" | "hold" | "followup" | "counter" | "typed" | "offline";

interface Line { product_id: string | null; name: string; qty: number; unit: string;
  unit_price: number | null; total: number | null; is_new: boolean }

interface Card {
  id: string;
  kind: "stock_in" | "sale" | "payment" | "amend" | "undo";
  title: string;                 // e.g. "Stock aaya", "Bikri", "Udhaar wapas"
  lines: Line[];
  customer: { id: string; name: string } | null;
  payment_mode: "cash" | "upi" | "udhaar" | null;
  total: number | null;
  countdown_ms: number;          // 4000 normally; 0 when requires_explicit
  requires_explicit: boolean;    // confusable numbers / > ₹2000 / price far from catalogue
  risk_flags: string[];          // "confusable_number" | "large_total" | "price_deviation" | "oversell" | "offline"
  big_digits: string | null;     // e.g. "20 × Parle-G = ₹200" shown huge when requires_explicit
  group_id: string | null;       // cards from one sentence share a group and confirm together
}

interface Question {
  id: string;
  kind: "quantity" | "customer" | "price" | "choose_product" | "choose_customer"
      | "choose_entry" | "confirm_new_product" | "confirm_new_customer" | "confirm_oversell";
  prompt: string;                // spoken + shown
  options: { id: string; label: string }[];   // tappable answers (may be empty)
  timeout_ms: number;            // 8000; client calls /api/question/timeout when it expires
}

interface EntryItem { product_id: string; name: string; qty: number; unit: string; unit_price: number; line_total: number }
interface Entry {
  id: string; type: "opening" | "stock_in" | "sale" | "payment" | "void";
  status: "active" | "pending" | "superseded" | "voided";
  payment_mode: "cash" | "upi" | "udhaar" | null;
  customer: { id: string; name: string } | null;
  total: number; created_at: string;            // ISO
  time_label: string;                           // "10:42"
  items: EntryItem[]; amends_entry_id: string | null;
  source: "command" | "counter" | "manual" | "offline";
  label: string;                                // one-line human description
}

interface CheckItem { id: string; created_at: string; transcript: string; reason: string; card: Card | null }

interface Snapshot {
  shop: { id: string; name: string; language: Lang };
  mode: Mode; counter_paused: boolean;
  tiles: { sales_today: number; udhaar_total: number; low_stock_count: number };
  activity: Entry[];                // today's entries newest first (incl. superseded/voided, shown struck)
  check_tray: CheckItem[];
  pending_cards: Card[];            // cards awaiting confirmation (usually 0 or 1 group)
  pending_question: Question | null;
}

interface TurnResponse {
  turn_id: string;
  transcript: string;               // raw STT text ("" if none)
  normalized: string;
  confidence: number;               // 0..1
  intent: string | null;            // jev intent
  status: "ignored" | "incomplete" | "needs_confirmation" | "question" | "saved"
        | "answer" | "cancelled" | "not_understood" | "error";
  speak: string | null;             // reply to speak (< 12 words, shop language). null = stay silent
  speak_when_quiet: boolean;        // counter mode: defer speaking until counter is quiet (~3s)
  sound: "beep" | "chime" | "error" | null;
  cards: Card[];                    // read-back cards (replaces pending_cards display)
  question: Question | null;
  saved: Entry[];
  fallback: "none" | "hold_to_talk" | "keypad";
  state: Snapshot;
}
```

## Endpoints

| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/api/config` | – | `{ shop, stt_provider: "wispr"\|"browser", tts_provider: "sarvam"\|"browser", llm: bool, languages: Lang[], vad: { preroll_ms, end_pause_ms, max_wait_ms, barge_in_ms } }` |
| PUT | `/api/shop` | `{ language?: Lang, name?: string }` | `Snapshot` |
| GET | `/api/state` | – | `Snapshot` |
| GET | `/api/products` | – | `{ id, name, aliases: string[], unit, price, stock, low_stock_threshold }[]` |
| GET | `/api/customers` | – | `{ id, name, aliases: string[], phone, balance }[]` |
| GET | `/api/entries?type=sale\|stock_in\|payment&days=1` | – | `Entry[]` |
| GET | `/api/restock` | – | `{ product_id, name, unit, stock, threshold, suggested_qty }[]` |
| GET | `/api/summary` | – | `{ speak: string, lines: string[] }` |
| POST | `/api/turn/audio` | multipart: `audio` (16 kHz mono PCM16 WAV), `meta` (JSON string, below) | `TurnResponse` |
| POST | `/api/turn/text` | `{ text, ...meta }` | `TurnResponse` |
| POST | `/api/turn/flush` | `{}` | `TurnResponse` (finalises a held `incomplete` turn) |
| POST | `/api/card/{id}/confirm` | – | `TurnResponse` (confirms the card's whole group) |
| POST | `/api/card/{id}/cancel` | – | `TurnResponse` |
| POST | `/api/card/{id}/timeout` | – | `TurnResponse` (4 s silence ⇒ save, unless requires_explicit) |
| POST | `/api/question/answer` | `{ option_id }` | `TurnResponse` |
| POST | `/api/question/timeout` | – | `TurnResponse` (moves to "Check karo") |
| POST | `/api/check/{id}/approve` | – | `TurnResponse` |
| POST | `/api/check/{id}/dismiss` | – | `TurnResponse` |
| POST | `/api/entries/{id}/undo` | – | `TurnResponse` |
| POST | `/api/mode` | `{ mode: Mode }` | `Snapshot` |
| POST | `/api/manual` | `{ action: "sale"\|"stock_in"\|"payment", product_id?, qty?, unit_price?, amount?, customer_id?, payment_mode? }` | `TurnResponse` (keypad fallback; still read back as a card) |
| POST | `/api/tts` | `{ text, language }` | `audio/wav` bytes, or **204** ⇒ client uses `speechSynthesis` |
| GET | `/api/events?token=` | SSE | `event: state` with `Snapshot` JSON after every change |

`meta` for turns:
```ts
{ mode: Mode; trigger: Trigger; speaker: Speaker; speaker_score: number | null;
  noise_db: number; snr_db: number; duration_ms: number; speech_ms: number;
  captured_at: string; offline_queued: boolean; client_turn_id: string }
```

Rules the client relies on:
- `status: "incomplete"` ⇒ keep listening up to `vad.max_wait_ms` (2000); send the next segment as a
  normal turn (server appends it) or call `/api/turn/flush` if nothing else is said.
- Command mode with trigger `wake`: the server ignores turns that don't start with "Kiro" unless a
  card/question is pending. `tap`/`hold` need no wake word.
- `sound: "beep"` = wake/turn accepted, `"chime"` = saved, `"error"` = failed.
- `fallback: "keypad"` ⇒ show the tap-buttons + number pad sheet.
