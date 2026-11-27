import { MEL_BANDS } from "./dsp";

/**
 * Lightweight speaker fingerprint: mean log-mel spectrum (mean-removed, so mic gain cancels)
 * over voiced frames plus median pitch. Not a neural speaker model — good enough to tell the
 * enrolled shopkeeper from a customer of different voice in most shops.
 */
export interface Voiceprint {
  mel: number[];
  f0: number;
  frames: number;
}

const KEY = "kiro.voiceprint";
const THR_KEY = "kiro.speaker.threshold";

export class VoiceAccumulator {
  private sum = new Float64Array(MEL_BANDS);
  private pitches: number[] = [];
  frames = 0;

  add(mel: Float64Array, f0: number): void {
    for (let i = 0; i < MEL_BANDS; i++) this.sum[i] += mel[i];
    if (f0 > 0) this.pitches.push(f0);
    this.frames++;
  }

  /** Add a whole phrase's print, weighted by its frame count (voice enrollment). */
  addPrint(vp: Voiceprint): void {
    for (let i = 0; i < MEL_BANDS; i++) this.sum[i] += vp.mel[i] * vp.frames;
    if (vp.f0 > 0) this.pitches.push(vp.f0);
    this.frames += vp.frames;
  }

  merge(other: VoiceAccumulator): void {
    for (let i = 0; i < MEL_BANDS; i++) this.sum[i] += other.sum[i];
    this.pitches.push(...other.pitches);
    this.frames += other.frames;
  }

  result(): Voiceprint | null {
    if (this.frames < 5) return null;
    const mean = Array.from(this.sum, (v) => v / this.frames);
    const avg = mean.reduce((a, b) => a + b, 0) / mean.length;
    const sorted = [...this.pitches].sort((a, b) => a - b);
    return {
      mel: mean.map((v) => v - avg),
      f0: sorted.length ? sorted[Math.floor(sorted.length / 2)] : 0,
      frames: this.frames,
    };
  }
}

export function similarity(ref: Voiceprint, probe: Voiceprint): number {
  let dot = 0;
  let na = 0;
  let nb = 0;
  for (let i = 0; i < MEL_BANDS; i++) {
    dot += ref.mel[i] * probe.mel[i];
    na += ref.mel[i] ** 2;
    nb += probe.mel[i] ** 2;
  }
  const cos = dot / Math.sqrt(na * nb + 1e-12);
  const pitchSim = ref.f0 > 0 && probe.f0 > 0 ? Math.exp(-Math.abs(Math.log2(probe.f0 / ref.f0)) * 3) : 0.5;
  return Math.max(0, Math.min(1, 0.75 * Math.max(0, cos) + 0.25 * pitchSim));
}

export function loadVoiceprint(): Voiceprint | null {
  try {
    const raw = localStorage.getItem(KEY);
    if (!raw) return null;
    const vp = JSON.parse(raw) as Voiceprint;
    return Array.isArray(vp.mel) && vp.mel.length === MEL_BANDS ? vp : null;
  } catch {
    return null;
  }
}

export function saveVoiceprint(vp: Voiceprint | null): void {
  try {
    if (vp) localStorage.setItem(KEY, JSON.stringify(vp));
    else localStorage.removeItem(KEY);
  } catch {
    /* storage unavailable */
  }
}

export function loadThreshold(): number {
  try {
    const v = parseFloat(localStorage.getItem(THR_KEY) ?? "");
    return Number.isFinite(v) ? v : 0.85;
  } catch {
    return 0.85;
  }
}

export function saveThreshold(v: number): void {
  try {
    localStorage.setItem(THR_KEY, String(v));
  } catch {
    /* storage unavailable */
  }
}
