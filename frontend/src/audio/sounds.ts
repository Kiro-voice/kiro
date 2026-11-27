// Feedback sounds synthesised with WebAudio (no assets to load).

let ctx: AudioContext | null = null;

function audio(): AudioContext {
  if (!ctx || ctx.state === "closed") ctx = new AudioContext();
  if (ctx.state === "suspended") void ctx.resume();
  return ctx;
}

function tone(freq: number, startOffset: number, dur: number, type: OscillatorType = "sine", gain = 0.18): void {
  const c = audio();
  const t0 = c.currentTime + startOffset;
  const osc = c.createOscillator();
  const g = c.createGain();
  osc.type = type;
  osc.frequency.setValueAtTime(freq, t0);
  g.gain.setValueAtTime(0, t0);
  g.gain.linearRampToValueAtTime(gain, t0 + 0.01);
  g.gain.exponentialRampToValueAtTime(0.0001, t0 + dur);
  osc.connect(g).connect(c.destination);
  osc.start(t0);
  osc.stop(t0 + dur + 0.02);
}

export function playSound(kind: "beep" | "chime" | "error" | null | undefined): void {
  if (!kind) return;
  try {
    if (kind === "beep") tone(880, 0, 0.12);
    else if (kind === "chime") {
      tone(660, 0, 0.18);
      tone(990, 0.12, 0.28);
    } else {
      tone(240, 0, 0.18, "triangle", 0.22);
      tone(180, 0.16, 0.25, "triangle", 0.22);
    }
  } catch {
    /* audio blocked until first gesture */
  }
}

export function unlockSounds(): void {
  try {
    audio();
  } catch {
    /* ignore */
  }
}
