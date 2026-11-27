import { analyzeFrame, logMel } from "./dsp";
import { Vad } from "./vad";
import { VoiceAccumulator, type Voiceprint } from "./voiceprint";
import { toWav16k } from "./wav";

const FRAME_MS = 20;
const MAX_SEGMENT_MS = 15000;
const TRAILING_KEEP_MS = 200;

// AudioWorklet that batches 128-sample render quanta into ~20 ms frames.
const WORKLET_SRC = `
class KiroCapture extends AudioWorkletProcessor {
  constructor(options) {
    super();
    this.size = options.processorOptions.frameSize;
    this.buf = new Float32Array(this.size);
    this.i = 0;
  }
  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (ch) {
      for (let k = 0; k < ch.length; k++) {
        this.buf[this.i++] = ch[k];
        if (this.i === this.size) {
          this.port.postMessage(this.buf, [this.buf.buffer]);
          this.buf = new Float32Array(this.size);
          this.i = 0;
        }
      }
    }
    return true;
  }
}
registerProcessor("kiro-capture", KiroCapture);
`;

export interface Segment {
  wav: Blob;
  durationMs: number;
  speechMs: number;
  noiseDb: number;
  snrDb: number;
  voice: Voiceprint | null;
  forced: boolean;
  capturedAt: string;
}

export interface EngineOptions {
  prerollMs: number;
  endPauseMs: number;
  sensitivity: number;
}

export interface EngineEvents {
  onSpeechStart?: () => void;
  onSpeechEnd?: () => void;
  onSegment?: (seg: Segment) => void;
  /** Fires every frame while speech is ongoing: continuous voiced ms + voice so far. */
  onSpeechProgress?: (voicedRunMs: number, voice: Voiceprint | null) => void;
  onLevel?: (level01: number) => void;
}

/**
 * Microphone → AudioWorklet → VAD → segments (with pre-roll) → 16 kHz WAV.
 * Also supports forced capture (hold-to-talk, enrollment).
 */
export class MicEngine {
  private ctx: AudioContext | null = null;
  private stream: MediaStream | null = null;
  private node: AudioWorkletNode | null = null;
  private vad: Vad;
  private preroll: Float32Array[] = [];
  private seg: Float32Array[] | null = null;
  private segSpeechFrames: boolean[] = [];
  private acc = new VoiceAccumulator();
  private forced = false;
  private forcedResolve: ((s: Segment | null) => void) | null = null;
  private sampleRate = 48000;
  /** When false, VAD still runs (barge-in, levels) but no segments are emitted. */
  emitSegments = true;
  events: EngineEvents = {};

  constructor(private opts: EngineOptions) {
    this.vad = new Vad(FRAME_MS, opts.endPauseMs, opts.sensitivity);
  }

  get running(): boolean {
    return !!this.ctx && this.ctx.state !== "closed";
  }

  get noiseDb(): number {
    return this.vad.floor;
  }

  get speaking(): boolean {
    return this.vad.inSpeech || this.forced;
  }

  setSensitivity(s: number): void {
    this.opts.sensitivity = s;
    this.vad.sensitivity = s;
  }

  async start(): Promise<void> {
    if (this.running) {
      await this.ctx!.resume();
      return;
    }
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
    });
    const ctx = new AudioContext();
    this.ctx = ctx;
    this.sampleRate = ctx.sampleRate;
    const url = URL.createObjectURL(new Blob([WORKLET_SRC], { type: "application/javascript" }));
    try {
      await ctx.audioWorklet.addModule(url);
    } finally {
      URL.revokeObjectURL(url);
    }
    const src = ctx.createMediaStreamSource(this.stream);
    const frameSize = Math.round((this.sampleRate * FRAME_MS) / 1000);
    this.node = new AudioWorkletNode(ctx, "kiro-capture", { processorOptions: { frameSize } });
    this.node.port.onmessage = (e: MessageEvent<Float32Array>) => this.onFrame(e.data);
    // Keep the node pulled by the graph without making any sound.
    const mute = ctx.createGain();
    mute.gain.value = 0;
    src.connect(this.node);
    this.node.connect(mute);
    mute.connect(ctx.destination);
    await ctx.resume();
  }

  async stop(): Promise<void> {
    this.node?.port.close();
    this.stream?.getTracks().forEach((t) => t.stop());
    await this.ctx?.close().catch(() => undefined);
    this.ctx = null;
    this.node = null;
    this.stream = null;
    this.seg = null;
    this.vad.reset();
  }

  /** Hold-to-talk / enrollment: record everything from now (plus pre-roll) until endForced(). */
  beginForced(): void {
    this.forced = true;
    this.seg = [...this.preroll];
    this.segSpeechFrames = this.preroll.map(() => false);
    this.acc = new VoiceAccumulator();
  }

  endForced(): Segment | null {
    if (!this.forced) return null;
    this.forced = false;
    const s = this.finishSegment(true);
    this.vad.reset();
    if (this.forcedResolve) {
      this.forcedResolve(s);
      this.forcedResolve = null;
    }
    return s;
  }

  /** Record for a fixed time (voice enrollment). */
  captureFor(ms: number): Promise<Segment | null> {
    return new Promise((resolve) => {
      this.beginForced();
      this.forcedResolve = resolve;
      window.setTimeout(() => this.endForced(), ms);
    });
  }

  private onFrame(frame: Float32Array): void {
    const f = analyzeFrame(frame, this.sampleRate);
    this.events.onLevel?.(Math.max(0, Math.min(1, (f.db + 70) / 60)));

    const { event, speech } = this.vad.push(f);

    if ((speech || this.forced) && f.voiced) {
      this.acc.add(logMel(f.dec, f.decRate), f.f0);
    }

    if (this.forced) {
      this.seg!.push(frame);
      this.segSpeechFrames.push(speech);
      if (this.seg!.length * FRAME_MS > 60000) this.endForced();
      return;
    }

    if (event === "start") {
      this.seg = [...this.preroll];
      this.segSpeechFrames = this.preroll.map(() => false);
      // Voice evidence from the onset frames is in the pre-roll; start a fresh accumulator here.
      const keep = this.acc;
      this.acc = new VoiceAccumulator();
      if (keep.frames < 50) this.acc.merge(keep);
      this.events.onSpeechStart?.();
    }

    if (this.seg) {
      this.seg.push(frame);
      this.segSpeechFrames.push(speech);
      this.events.onSpeechProgress?.(this.vad.voicedRunMs, this.acc.frames >= 5 ? this.acc.result() : null);
      if (event === "end" || this.seg.length * FRAME_MS >= MAX_SEGMENT_MS) {
        if (event !== "end") this.vad.reset();
        this.events.onSpeechEnd?.();
        const s = this.finishSegment(false);
        if (s && this.emitSegments) this.events.onSegment?.(s);
      }
    } else {
      this.preroll.push(frame);
      const maxFrames = Math.ceil(this.opts.prerollMs / FRAME_MS);
      while (this.preroll.length > maxFrames) this.preroll.shift();
      if (!speech) this.acc = new VoiceAccumulator();
    }
  }

  private finishSegment(forced: boolean): Segment | null {
    const frames = this.seg;
    const flags = this.segSpeechFrames;
    this.seg = null;
    this.segSpeechFrames = [];
    this.preroll = [];
    const voice = this.acc.result();
    this.acc = new VoiceAccumulator();
    if (!frames || frames.length === 0) return null;
    // Trim the trailing end-of-turn silence (keep a little tail so the last syllable isn't clipped).
    let end = frames.length;
    if (!forced) {
      let lastSpeech = flags.lastIndexOf(true);
      if (lastSpeech < 0) lastSpeech = frames.length - 1;
      end = Math.min(frames.length, lastSpeech + 1 + Math.ceil(TRAILING_KEEP_MS / FRAME_MS));
    }
    const kept = frames.slice(0, end);
    const speechMs = flags.slice(0, end).filter(Boolean).length * FRAME_MS;
    return {
      wav: toWav16k(kept, this.sampleRate),
      durationMs: kept.length * FRAME_MS,
      speechMs,
      noiseDb: Math.round(this.vad.floor * 10) / 10,
      snrDb: Math.round(this.vad.snrDb() * 10) / 10,
      voice,
      forced,
      capturedAt: new Date().toISOString(),
    };
  }
}
