import { api } from "../api";
import type { Lang } from "../types";
import { BCP47 } from "./lang";

/**
 * Speaks Kiro's replies: server TTS (Indian voice) when available, else browser speechSynthesis.
 * Supports being cut off (barge-in).
 */
export class Speaker {
  private audioEl: HTMLAudioElement | null = null;
  private objectUrl: string | null = null;
  private serverTts = true;
  private gen = 0;
  speaking = false;
  lastText = "";
  lastEndedAt = 0;
  onChange?: (speaking: boolean) => void;

  private set(v: boolean): void {
    this.speaking = v;
    if (!v) this.lastEndedAt = Date.now();
    this.onChange?.(v);
  }

  async speak(text: string, lang: Lang): Promise<void> {
    this.stop();
    const gen = ++this.gen;
    this.lastText = text;
    this.set(true);
    try {
      if (this.serverTts) {
        const blob = await api.tts(text, lang).catch(() => null);
        if (gen !== this.gen) return;
        if (blob && blob.size > 0) {
          await this.playBlob(blob, gen);
          return;
        }
        if (blob === null) this.serverTts = false; // 204 ⇒ no provider configured
      }
      await this.browserSpeak(text, lang, gen);
    } finally {
      if (gen === this.gen) this.set(false);
    }
  }

  private playBlob(blob: Blob, gen: number): Promise<void> {
    return new Promise((resolve) => {
      this.objectUrl = URL.createObjectURL(blob);
      const el = new Audio(this.objectUrl);
      this.audioEl = el;
      const done = () => {
        if (this.objectUrl) URL.revokeObjectURL(this.objectUrl);
        this.objectUrl = null;
        resolve();
      };
      el.onended = done;
      el.onerror = done;
      el.onpause = done;
      if (gen !== this.gen) return done();
      el.play().catch(done);
    });
  }

  private browserSpeak(text: string, lang: Lang, gen: number): Promise<void> {
    return new Promise((resolve) => {
      if (!("speechSynthesis" in window) || gen !== this.gen) return resolve();
      const u = new SpeechSynthesisUtterance(text);
      const code = BCP47[lang];
      u.lang = code;
      const voices = window.speechSynthesis.getVoices();
      const voice = voices.find((v) => v.lang === code) ?? voices.find((v) => v.lang.startsWith(code.slice(0, 2)));
      if (voice) u.voice = voice;
      u.rate = 1.05;
      u.onend = () => resolve();
      u.onerror = () => resolve();
      window.speechSynthesis.speak(u);
    });
  }

  stop(): void {
    this.gen++;
    if (this.audioEl) {
      this.audioEl.pause();
      this.audioEl = null;
    }
    if ("speechSynthesis" in window) window.speechSynthesis.cancel();
    if (this.speaking) this.set(false);
  }
}
