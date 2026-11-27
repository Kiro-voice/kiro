import type { FrameFeatures } from "./dsp";

/**
 * Energy VAD with an adaptive noise floor and a voicing check.
 * The required margin over the floor grows as the shop gets noisier (stricter in noisy shops).
 */
export class Vad {
  floor = -60;
  inSpeech = false;
  private silenceMs = 0;
  private history: { speech: boolean; voiced: boolean }[] = [];
  /** Speech ms in the current segment. */
  speechMs = 0;
  /** Continuous voiced speech (gaps ≤ 120 ms bridged) — used for barge-in. */
  voicedRunMs = 0;
  private gapMs = 0;
  private dbSum = 0;
  private dbCount = 0;

  constructor(public frameMs: number, public endPauseMs: number, public sensitivity = 0.5) {}

  margin(): number {
    const base = 14 - 8 * this.sensitivity; // 6..14 dB
    const noisy = Math.max(0, Math.min(10, (this.floor + 50) * 0.5)); // +0..10 dB once floor > -50 dBFS
    return base + noisy;
  }

  /** Average speech level over the floor for the current segment. */
  snrDb(): number {
    return this.dbCount ? this.dbSum / this.dbCount - this.floor : 0;
  }

  push(f: FrameFeatures): { event: "start" | "end" | null; speech: boolean } {
    const thr = this.floor + this.margin();
    const loud = f.db > thr;
    // Voiced frames, or unvoiced-but-clearly-loud fricatives ("s", "sh") inside speech.
    const speech = loud && (f.voiced || (this.inSpeech && f.zcr > 0.08 && f.zcr < 0.5 && f.db > thr + 4));

    if (!speech) {
      // Track the floor: fast when the level drops, slow when it rises.
      const a = f.db < this.floor ? 0.3 : this.inSpeech ? 0.002 : 0.03;
      this.floor = Math.max(-90, this.floor * (1 - a) + f.db * a);
    }

    this.history.push({ speech, voiced: f.voiced });
    if (this.history.length > 6) this.history.shift();

    let event: "start" | "end" | null = null;
    if (!this.inSpeech) {
      const sp = this.history.filter((h) => h.speech).length;
      const vo = this.history.filter((h) => h.voiced && h.speech).length;
      if (sp >= 4 && vo >= 2) {
        this.inSpeech = true;
        this.silenceMs = 0;
        this.speechMs = sp * this.frameMs;
        this.voicedRunMs = vo * this.frameMs;
        this.gapMs = 0;
        this.dbSum = 0;
        this.dbCount = 0;
        event = "start";
      }
    } else {
      if (speech) {
        this.silenceMs = 0;
        this.speechMs += this.frameMs;
        this.dbSum += f.db;
        this.dbCount++;
      } else {
        this.silenceMs += this.frameMs;
      }
      if (speech && f.voiced) {
        this.voicedRunMs += this.frameMs + this.gapMs;
        this.gapMs = 0;
      } else {
        this.gapMs += this.frameMs;
        if (this.gapMs > 120) {
          this.voicedRunMs = 0;
          this.gapMs = 0;
        }
      }
      if (this.silenceMs >= this.endPauseMs) {
        this.inSpeech = false;
        this.voicedRunMs = 0;
        event = "end";
      }
    }
    return { event, speech };
  }

  reset(): void {
    this.inSpeech = false;
    this.silenceMs = 0;
    this.speechMs = 0;
    this.voicedRunMs = 0;
    this.history = [];
  }
}
