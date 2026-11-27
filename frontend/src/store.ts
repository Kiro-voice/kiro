import { useSyncExternalStore } from "react";
import type { Card, Config, Question, Snapshot, TurnResponse } from "./types";

export type MicState = "off" | "idle" | "listening" | "capturing" | "processing" | "speaking";

export interface Toast {
  id: number;
  text: string;
  tone: "info" | "warn" | "error";
}

export interface AppState {
  config: Config | null;
  snap: Snapshot | null;
  /** Cards from the most recent turn; falls back to snapshot.pending_cards. */
  cards: Card[];
  question: Question | null;
  transcript: string;
  lastReply: string | null;
  micState: MicState;
  /** True while VAD hears speech — countdowns pause. */
  userSpeaking: boolean;
  holdActive: boolean;
  tapActive: boolean;
  keypadOpen: boolean;
  holdHint: boolean;
  offlinePending: number;
  online: boolean;
  unauthorized: boolean;
  level: number; // 0..1 mic level for the meter
  toasts: Toast[];
  /** Bumped on every snapshot so screens can refetch their lists. */
  version: number;
}

const initial: AppState = {
  config: null,
  snap: null,
  cards: [],
  question: null,
  transcript: "",
  lastReply: null,
  micState: "off",
  userSpeaking: false,
  holdActive: false,
  tapActive: false,
  keypadOpen: false,
  holdHint: false,
  offlinePending: 0,
  online: typeof navigator === "undefined" ? true : navigator.onLine,
  unauthorized: false,
  level: 0,
  toasts: [],
  version: 0,
};

let state: AppState = initial;
const listeners = new Set<() => void>();

export function getState(): AppState {
  return state;
}

export function setState(patch: Partial<AppState> | ((s: AppState) => Partial<AppState>)): void {
  const p = typeof patch === "function" ? patch(state) : patch;
  state = { ...state, ...p };
  listeners.forEach((l) => l());
}

export function subscribe(fn: () => void): () => void {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

export function useStore<T>(selector: (s: AppState) => T): T {
  return useSyncExternalStore(subscribe, () => selector(state));
}

export function applySnapshot(snap: Snapshot): void {
  setState((s) => ({
    snap,
    cards: snap.pending_cards,
    question: snap.pending_question,
    version: s.version + 1,
  }));
}

export function applyTurn(resp: TurnResponse): void {
  const snap = resp.state;
  // The turn's cards are the read-back; the snapshot is the source of truth for what is still pending.
  const cards = snap.pending_cards.length ? snap.pending_cards : resp.status === "needs_confirmation" ? resp.cards : [];
  const question = snap.pending_question ?? (resp.status === "question" ? resp.question : null);
  setState((s) => ({
    snap,
    cards,
    question,
    transcript: resp.transcript || s.transcript,
    lastReply: resp.speak ?? s.lastReply,
    keypadOpen: resp.fallback === "keypad" ? true : s.keypadOpen,
    holdHint: resp.fallback === "hold_to_talk" ? true : resp.status === "saved" ? false : s.holdHint,
    version: s.version + 1,
  }));
}

let toastId = 0;
export function toast(text: string, tone: Toast["tone"] = "info", ms = 3500): void {
  const id = ++toastId;
  setState((s) => ({ toasts: [...s.toasts, { id, text, tone }] }));
  window.setTimeout(() => setState((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })), ms);
}
