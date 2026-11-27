// Mirrors docs/API.md — keep in sync with the backend contract.

export type Lang = "hinglish" | "hindi" | "english" | "tamil" | "bengali";
export type Mode = "command" | "counter";
export type Speaker = "shopkeeper" | "other" | "unknown";
export type Trigger = "wake" | "tap" | "hold" | "followup" | "counter" | "typed" | "offline";
export type PaymentMode = "cash" | "upi" | "udhaar";

export interface Line {
  product_id: string | null;
  name: string;
  qty: number;
  unit: string;
  unit_price: number | null;
  total: number | null;
  is_new: boolean;
}

export interface Card {
  id: string;
  kind: "stock_in" | "sale" | "payment" | "amend" | "undo";
  title: string;
  lines: Line[];
  customer: { id: string; name: string } | null;
  payment_mode: PaymentMode | null;
  total: number | null;
  countdown_ms: number;
  requires_explicit: boolean;
  risk_flags: string[];
  big_digits: string | null;
  group_id: string | null;
}

export type QuestionKind =
  | "quantity"
  | "customer"
  | "price"
  | "choose_product"
  | "choose_customer"
  | "choose_entry"
  | "confirm_new_product"
  | "confirm_new_customer"
  | "confirm_oversell";

export interface Question {
  id: string;
  kind: QuestionKind;
  prompt: string;
  options: { id: string; label: string }[];
  timeout_ms: number;
}

export interface EntryItem {
  product_id: string;
  name: string;
  qty: number;
  unit: string;
  unit_price: number;
  line_total: number;
}

export interface Entry {
  id: string;
  type: "opening" | "stock_in" | "sale" | "payment" | "void";
  status: "active" | "pending" | "superseded" | "voided";
  payment_mode: PaymentMode | null;
  customer: { id: string; name: string } | null;
  total: number;
  created_at: string;
  time_label: string;
  items: EntryItem[];
  amends_entry_id: string | null;
  source: "command" | "counter" | "manual" | "offline";
  label: string;
}

export interface CheckItem {
  id: string;
  created_at: string;
  transcript: string;
  reason: string;
  card: Card | null;
}

export interface Shop {
  id: string;
  name: string;
  language: Lang;
}

export interface Snapshot {
  shop: Shop;
  mode: Mode;
  counter_paused: boolean;
  tiles: { sales_today: number; udhaar_total: number; low_stock_count: number };
  activity: Entry[];
  check_tray: CheckItem[];
  pending_cards: Card[];
  pending_question: Question | null;
}

export type TurnStatus =
  | "ignored"
  | "incomplete"
  | "needs_confirmation"
  | "question"
  | "saved"
  | "answer"
  | "cancelled"
  | "not_understood"
  | "error";

export interface TurnResponse {
  turn_id: string;
  transcript: string;
  normalized: string;
  confidence: number;
  intent: string | null;
  status: TurnStatus;
  speak: string | null;
  speak_when_quiet: boolean;
  sound: "beep" | "chime" | "error" | null;
  cards: Card[];
  question: Question | null;
  saved: Entry[];
  fallback: "none" | "hold_to_talk" | "keypad";
  state: Snapshot;
}

export interface Config {
  shop: Shop;
  stt_provider: "wispr" | "browser";
  tts_provider: "sarvam" | "browser";
  llm: boolean;
  languages: Lang[];
  vad: { preroll_ms: number; end_pause_ms: number; max_wait_ms: number; barge_in_ms: number };
}

export interface Product {
  id: string;
  name: string;
  aliases: string[];
  unit: string;
  price: number;
  stock: number;
  low_stock_threshold: number;
}

export interface Customer {
  id: string;
  name: string;
  aliases: string[];
  phone: string | null;
  balance: number;
}

export interface RestockItem {
  product_id: string;
  name: string;
  unit: string;
  stock: number;
  threshold: number;
  suggested_qty: number;
}

export interface Summary {
  speak: string;
  lines: string[];
}

export interface TurnMeta {
  mode: Mode;
  trigger: Trigger;
  speaker: Speaker;
  speaker_score: number | null;
  noise_db: number;
  snr_db: number;
  duration_ms: number;
  speech_ms: number;
  captured_at: string;
  offline_queued: boolean;
  client_turn_id: string;
}

export interface ManualRequest {
  action: "sale" | "stock_in" | "payment";
  product_id?: string;
  qty?: number;
  unit_price?: number;
  amount?: number;
  customer_id?: string;
  payment_mode?: PaymentMode;
}
