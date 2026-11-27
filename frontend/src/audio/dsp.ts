// Small DSP toolkit: decimation, level, zero-crossings, pitch, FFT, mel filterbank.

export const MEL_BANDS = 24;
const FFT_SIZE = 512;

/** Integer-factor decimation with box-filter anti-aliasing, targeting ~16 kHz. */
export function decimate(x: Float32Array, sampleRate: number): { y: Float32Array; rate: number } {
  const factor = Math.max(1, Math.round(sampleRate / 16000));
  if (factor === 1) return { y: x, rate: sampleRate };
  const n = Math.floor(x.length / factor);
  const y = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    let s = 0;
    const o = i * factor;
    for (let k = 0; k < factor; k++) s += x[o + k];
    y[i] = s / factor;
  }
  return { y, rate: sampleRate / factor };
}

export function rmsDb(x: Float32Array): number {
  let s = 0;
  for (let i = 0; i < x.length; i++) s += x[i] * x[i];
  const rms = Math.sqrt(s / Math.max(1, x.length));
  return 20 * Math.log10(rms + 1e-9);
}

export function zeroCrossingRate(x: Float32Array): number {
  let c = 0;
  for (let i = 1; i < x.length; i++) if (x[i - 1] >= 0 !== x[i] >= 0) c++;
  return c / Math.max(1, x.length - 1);
}

/**
 * Normalised autocorrelation pitch estimate (75–400 Hz).
 * strength ≈ periodicity (0..1); frames with strength > ~0.45 are voiced.
 */
export function pitch(x: Float32Array, rate: number): { f0: number; strength: number } {
  const n = x.length;
  const minLag = Math.max(2, Math.floor(rate / 400));
  const maxLag = Math.min(Math.floor(rate / 75), n - 2);
  if (maxLag <= minLag) return { f0: 0, strength: 0 };
  let mean = 0;
  for (let i = 0; i < n; i++) mean += x[i];
  mean /= n;
  const d = new Float32Array(n);
  let energy = 0;
  for (let i = 0; i < n; i++) {
    d[i] = x[i] - mean;
    energy += d[i] * d[i];
  }
  if (energy < 1e-7) return { f0: 0, strength: 0 };
  let best = 0;
  let bestLag = 0;
  for (let lag = minLag; lag <= maxLag; lag++) {
    let c = 0;
    let e1 = 0;
    let e2 = 0;
    for (let i = 0; i < n - lag; i++) {
      c += d[i] * d[i + lag];
      e1 += d[i] * d[i];
      e2 += d[i + lag] * d[i + lag];
    }
    const r = c / Math.sqrt(e1 * e2 + 1e-12);
    if (r > best) {
      best = r;
      bestLag = lag;
    }
  }
  return { f0: bestLag ? rate / bestLag : 0, strength: Math.max(0, best) };
}

/** In-place iterative radix-2 FFT. */
function fft(re: Float64Array, im: Float64Array): void {
  const n = re.length;
  for (let i = 1, j = 0; i < n; i++) {
    let bit = n >> 1;
    for (; j & bit; bit >>= 1) j ^= bit;
    j ^= bit;
    if (i < j) {
      [re[i], re[j]] = [re[j], re[i]];
      [im[i], im[j]] = [im[j], im[i]];
    }
  }
  for (let len = 2; len <= n; len <<= 1) {
    const ang = (-2 * Math.PI) / len;
    const wr = Math.cos(ang);
    const wi = Math.sin(ang);
    for (let i = 0; i < n; i += len) {
      let cr = 1;
      let ci = 0;
      for (let k = 0; k < len / 2; k++) {
        const ar = re[i + k];
        const ai = im[i + k];
        const br = re[i + k + len / 2] * cr - im[i + k + len / 2] * ci;
        const bi = re[i + k + len / 2] * ci + im[i + k + len / 2] * cr;
        re[i + k] = ar + br;
        im[i + k] = ai + bi;
        re[i + k + len / 2] = ar - br;
        im[i + k + len / 2] = ai - bi;
        const ncr = cr * wr - ci * wi;
        ci = cr * wi + ci * wr;
        cr = ncr;
      }
    }
  }
}

const hz2mel = (f: number) => 2595 * Math.log10(1 + f / 700);
const mel2hz = (m: number) => 700 * (10 ** (m / 2595) - 1);

const filterCache = new Map<number, Float64Array[]>();
function melFilters(rate: number): Float64Array[] {
  const key = Math.round(rate);
  const hit = filterCache.get(key);
  if (hit) return hit;
  const bins = FFT_SIZE / 2 + 1;
  const lo = hz2mel(80);
  const hi = hz2mel(Math.min(7600, rate / 2 - 100));
  const pts: number[] = [];
  for (let i = 0; i < MEL_BANDS + 2; i++) pts.push(mel2hz(lo + ((hi - lo) * i) / (MEL_BANDS + 1)));
  const binOf = (f: number) => (f / rate) * FFT_SIZE;
  const filters: Float64Array[] = [];
  for (let b = 0; b < MEL_BANDS; b++) {
    const f = new Float64Array(bins);
    const l = binOf(pts[b]);
    const c = binOf(pts[b + 1]);
    const r = binOf(pts[b + 2]);
    for (let k = 0; k < bins; k++) {
      if (k > l && k <= c) f[k] = (k - l) / (c - l);
      else if (k > c && k < r) f[k] = (r - k) / (r - c);
    }
    filters.push(f);
  }
  filterCache.set(key, filters);
  return filters;
}

/** Log mel-band energies of one (decimated) frame. */
export function logMel(x: Float32Array, rate: number): Float64Array {
  const re = new Float64Array(FFT_SIZE);
  const im = new Float64Array(FFT_SIZE);
  const n = Math.min(x.length, FFT_SIZE);
  for (let i = 0; i < n; i++) re[i] = x[i] * (0.54 - 0.46 * Math.cos((2 * Math.PI * i) / (n - 1)));
  fft(re, im);
  const bins = FFT_SIZE / 2 + 1;
  const power = new Float64Array(bins);
  for (let k = 0; k < bins; k++) power[k] = re[k] * re[k] + im[k] * im[k];
  const out = new Float64Array(MEL_BANDS);
  const filters = melFilters(rate);
  for (let b = 0; b < MEL_BANDS; b++) {
    let s = 0;
    const f = filters[b];
    for (let k = 0; k < bins; k++) s += f[k] * power[k];
    out[b] = Math.log(s + 1e-10);
  }
  return out;
}

export interface FrameFeatures {
  db: number;
  zcr: number;
  f0: number;
  voiced: boolean;
  /** Decimated samples (reused for mel features on demand). */
  dec: Float32Array;
  decRate: number;
}

export function analyzeFrame(frame: Float32Array, sampleRate: number): FrameFeatures {
  const { y, rate } = decimate(frame, sampleRate);
  const db = rmsDb(y);
  const zcr = zeroCrossingRate(y);
  // Skip the (costly) pitch search on near-silent frames.
  const p = db > -70 ? pitch(y, rate) : { f0: 0, strength: 0 };
  const voiced = p.strength > 0.45 && p.f0 >= 75 && p.f0 <= 400;
  return { db, zcr, f0: voiced ? p.f0 : 0, voiced, dec: y, decRate: rate };
}
