import { api, ApiError, NetworkError } from "../api";
import { BrowserStt } from "../audio/browserStt";
import { MicEngine, type Segment } from "../audio/engine";
import { BCP47 } from "../audio/lang";
import { playSound, unlockSounds } from "../audio/sounds";
import { Speaker as TtsPlayer } from "../audio/tts";
import { loadThreshold, loadVoiceprint, similarity, type Voiceprint } from "../audio/voiceprint";
import { offlineQueue } from "../offline/queue";
import { applySnapshot, applyTurn, getState, setState, toast } from "../store";
import type { Config, Lang, Speaker, Trigger, TurnMeta, TurnResponse } from "../types";

const HOLD_MS = 350;
const TAP_LISTEN_MS = 8000;
const QUIET_MS = 3000;
const SETTINGS_KEY = "kiro.voice.settings";

export interface VoiceSettings {
  alwaysListen: boolean; // Command mode: listen for "Kiro" all the time
  sensitivity: number; // 0 strict .. 1 sensitive
}

export function loadVoiceSettings(): VoiceSettings {
  try {
    const raw = localStorage.getItem(SETTINGS_KEY);
    if (raw) return { alwaysListen: true, sensitivity: 0.5, ...JSON.parse(raw) };
  } catch {
    /* ignore */
  }
  return { alwaysListen: true, sensitivity: 0.5 };
}

function saveVoiceSettings(s: VoiceSettings): void {
  try {
    localStorage.setItem(SETTINGS_KEY, JSON.stringify(s));
  } catch {
    /* ignore */
  }
}

const uid = () =>
  typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(36).slice(2)}`;

/**
 * Orchestrates mic → turns → replies:
 * triggers (wake/tap/hold/counter/followup), end-of-turn continuation, barge-in,
 * deferred speech in Counter mode, offline queueing and draining.
 */
export class VoiceController {
  engine: MicEngine | null = null;
  tts = new TtsPlayer();
  private stt: BrowserStt | null = null;
  private config: Config | null = null;
  settings = loadVoiceSettings();
  private voiceprint: Voiceprint | null = loadVoiceprint();
  private threshold = loadThreshold();

  private tapUntil = 0;
  private holdTimer: number | null = null;
  private holding = false;
  private awaitingContinuation: Trigger | null = null;
  private continuationTimer: number | null = null;
  private bargedIn = false;
  private bargeVoice: Voiceprint | null = null;
  private lastSpeechAt = 0;
  private deferred: string | null = null;
  private inflight: Promise<unknown> = Promise.resolve();
  private draining = false;
  private lastSegmentVoice: { voice: Voiceprint | null; at: number } | null = null;
  started = false;

  constructor() {
    this.tts.onChange = (speaking) => {
      this.updateMicState(speaking);
      this.halfDuplex(speaking);
    };
    window.addEventListener("online", () => {
      setState({ online: true });
      void this.drainOffline();
    });
    window.addEventListener("offline", () => setState({ online: false }));
    void offlineQueue.count().then((n) => setState({ offlinePending: n }));
    window.setInterval(() => this.flushDeferredSpeech(), 500);
  }

  // ---------- lifecycle ----------

  setConfig(cfg: Config): void {
    this.config = cfg;
  }

  private get lang(): Lang {
    return getState().snap?.shop.language ?? this.config?.shop.language ?? "hinglish";
  }

  private get mode() {
    return getState().snap?.mode ?? "command";
  }

  private get browserMode(): boolean {
    return this.config?.stt_provider === "browser";
  }

  async start(): Promise<void> {
    unlockSounds();
    if (!this.config) return;
    const vad = this.config.vad;
    if (!this.engine) {
      this.engine = new MicEngine({
        prerollMs: vad.preroll_ms,
        endPauseMs: vad.end_pause_ms,
        sensitivity: this.settings.sensitivity,
      });
      this.engine.events = {
        onLevel: (level) => {
          const s = getState();
          if (Math.abs(s.level - level) > 0.04) setState({ level });
        },
        onSpeechStart: () => {
          this.lastSpeechAt = Date.now();
          if (this.continuationTimer) {
            window.clearTimeout(this.continuationTimer);
            this.continuationTimer = null;
          }
          setState({ userSpeaking: true });
          this.updateMicState();
        },
        onSpeechEnd: () => {
          this.lastSpeechAt = Date.now();
          setState({ userSpeaking: false });
          this.updateMicState();
        },
        onSpeechProgress: (voicedMs, voice) => this.maybeBargeIn(voicedMs, voice),
        onSegment: (seg) => this.onSegment(seg),
      };
    }
    try {
      await this.engine.start();
    } catch (err) {
      toast("Mic nahi khula — permission check karo", "error", 6000);
      throw err;
    }
    if (this.browserMode) {
      this.stt?.stop();
      this.stt = new BrowserStt(
        (text) => this.onBrowserFinal(text),
        (text) => setState({ transcript: text }),
        (msg) => toast(msg, "error", 6000),
      );
      this.stt.start(BCP47[this.lang]);
    }
    this.started = true;
    this.applyListeningPolicy();
    this.updateMicState();
  }

  async stop(): Promise<void> {
    this.stt?.stop();
    this.stt = null;
    await this.engine?.stop();
    this.started = false;
    setState({ micState: "off", userSpeaking: false });
  }

  updateSettings(patch: Partial<VoiceSettings>): void {
    this.settings = { ...this.settings, ...patch };
    saveVoiceSettings(this.settings);
    this.engine?.setSensitivity(this.settings.sensitivity);
    this.applyListeningPolicy();
  }

  setVoiceprint(vp: Voiceprint | null, threshold?: number): void {
    this.voiceprint = vp;
    if (threshold !== undefined) this.threshold = threshold;
  }

  /** Language changed: restart browser STT in the new language. */
  onLanguageChanged(): void {
    if (this.browserMode && this.stt) this.stt.start(BCP47[this.lang]);
  }

  /** Segments are emitted when something should be listening (always-listen, counter, tap, pending dialog). */
  applyListeningPolicy(): void {
    if (!this.engine) return;
    this.engine.emitSegments = true; // gating happens in onSegment so barge-in/levels always work
    this.updateMicState();
  }

  private shouldListen(): boolean {
    const s = getState();
    if (this.holding || Date.now() < this.tapUntil || this.awaitingContinuation) return true;
    if (this.mode === "counter") return true;
    if (s.cards.length || s.question) return true;
    return this.settings.alwaysListen;
  }

  private updateMicState(speakingOverride?: boolean): void {
    const s = getState();
    const ttsSpeaking = speakingOverride ?? this.tts.speaking;
    let micState: typeof s.micState = "off";
    if (this.started) {
      if (ttsSpeaking) micState = "speaking";
      else if (this.holding || s.userSpeaking) micState = "capturing";
      else if (this.shouldListen()) micState = "listening";
      else micState = "idle";
    }
    if (micState !== s.micState || s.holdActive !== this.holding || s.tapActive !== Date.now() < this.tapUntil) {
      setState({ micState, holdActive: this.holding, tapActive: Date.now() < this.tapUntil });
    }
  }

  // ---------- triggers ----------

  /** Mic button pointer down: becomes hold-to-talk after 350 ms, else a tap on release. */
  pressStart(): void {
    unlockSounds();
    if (!this.started) {
      void this.start().catch(() => undefined);
    }
    this.tts.stop();
    this.holdTimer = window.setTimeout(() => {
      this.holdTimer = null;
      this.holding = true;
      playSound("beep");
      this.engine?.beginForced();
      this.updateMicState();
    }, HOLD_MS);
  }

  pressEnd(): void {
    if (this.holdTimer) {
      window.clearTimeout(this.holdTimer);
      this.holdTimer = null;
      this.tap();
      return;
    }
    if (this.holding) {
      this.holding = false;
      const seg = this.engine?.endForced();
      this.updateMicState();
      if (this.browserMode) {
        // Browser STT keeps streaming; results within the next second count as "hold".
        this.tapUntil = Date.now() + 1500;
        return;
      }
      if (seg && seg.speechMs >= 150) void this.sendSegment(seg, "hold");
      else setState({ transcript: "" });
    }
  }

  pressCancel(): void {
    if (this.holdTimer) window.clearTimeout(this.holdTimer);
    this.holdTimer = null;
    if (this.holding) {
      this.holding = false;
      this.engine?.endForced();
      this.updateMicState();
    }
  }

  tap(): void {
    playSound("beep");
    this.tts.stop();
    this.tapUntil = Date.now() + TAP_LISTEN_MS;
    this.updateMicState();
    window.setTimeout(() => this.updateMicState(), TAP_LISTEN_MS + 50);
  }

  // ---------- barge-in ----------

  private speakerOf(voice: Voiceprint | null): { speaker: Speaker; score: number | null } {
    if (!this.voiceprint) return { speaker: "unknown", score: null };
    if (!voice) return { speaker: "unknown", score: null };
    const score = similarity(this.voiceprint, voice);
    return { speaker: score >= this.threshold ? "shopkeeper" : "other", score: Math.round(score * 1000) / 1000 };
  }

  private maybeBargeIn(voicedMs: number, voice: Voiceprint | null): void {
    this.lastSpeechAt = Date.now();
    if (!this.tts.speaking || this.bargedIn) return;
    const need = this.config?.vad.barge_in_ms ?? 500;
    if (voicedMs < need) return; // coughs, clicks, short "haan" from a customer
    const { speaker } = this.speakerOf(voice);
    if (this.voiceprint && speaker !== "shopkeeper") return; // other voices never interrupt
    this.bargedIn = true;
    this.bargeVoice = voice;
    this.tts.stop();
  }

  // ---------- turns ----------

  private triggerFor(): Trigger | null {
    if (this.holding) return "hold";
    if (this.awaitingContinuation) return this.awaitingContinuation;
    const s = getState();
    // A pending read-back card or question means this speech is probably its answer.
    if (s.cards.length || s.question) return this.mode === "counter" ? "counter" : "followup";
    if (Date.now() < this.tapUntil) return "tap";
    if (this.mode === "counter") return "counter";
    if (this.settings.alwaysListen) return "wake";
    return null;
  }

  private onSegment(seg: Segment): void {
    this.lastSegmentVoice = { voice: seg.voice, at: Date.now() };
    if (this.browserMode) return; // transcription comes from the browser recogniser
    // While Kiro talks, only a confirmed barge-in gets through (echo / TV / customers are dropped).
    const ttsRecentlyEnded = Date.now() - this.tts.lastEndedAt < 250;
    if ((this.tts.speaking || ttsRecentlyEnded) && !this.bargedIn) return;
    const trigger = this.triggerFor();
    this.bargedIn = false;
    if (!trigger) return;
    if (seg.speechMs < 120) return;
    if (trigger === "tap") this.tapUntil = 0;
    void this.sendSegment(seg, trigger);
  }

  private buildMeta(
    trigger: Trigger,
    seg: Pick<Segment, "durationMs" | "speechMs" | "noiseDb" | "snrDb" | "capturedAt" | "voice"> | null,
  ): TurnMeta {
    const voice = seg?.voice ?? this.bargeVoice ?? null;
    this.bargeVoice = null;
    const { speaker, score } = this.speakerOf(voice);
    return {
      mode: this.mode,
      trigger,
      speaker,
      speaker_score: score,
      noise_db: seg?.noiseDb ?? Math.round((this.engine?.noiseDb ?? -60) * 10) / 10,
      snr_db: seg?.snrDb ?? 20,
      duration_ms: seg?.durationMs ?? 0,
      speech_ms: seg?.speechMs ?? 0,
      captured_at: seg?.capturedAt ?? new Date().toISOString(),
      offline_queued: false,
      client_turn_id: uid(),
    };
  }

  private async sendSegment(seg: Segment, trigger: Trigger): Promise<void> {
    const meta = this.buildMeta(trigger, seg);
    if (!navigator.onLine) {
      await this.enqueue(seg.wav, null, meta);
      return;
    }
    await this.run(() => api.turnAudio(seg.wav, meta), { wav: seg.wav, text: null, meta });
  }

  /**
   * Browser speech recognition can't tell Kiro's voice from the shopkeeper's, and it finalises
   * text up to a second after audio ends, so a "was Kiro speaking?" check at result time misses
   * echoes. Instead the recogniser is switched off while Kiro talks and resumed shortly after.
   * (The Wispr path is gated per audio segment in onSegment.)
   */
  private resumeTimer: number | null = null;
  private halfDuplex(speaking: boolean): void {
    if (!this.browserMode || !this.stt) return;
    if (this.resumeTimer !== null) {
      window.clearTimeout(this.resumeTimer);
      this.resumeTimer = null;
    }
    if (speaking) {
      this.stt.stop();
      return;
    }
    this.resumeTimer = window.setTimeout(() => {
      this.resumeTimer = null;
      if (this.browserMode && this.stt && !this.tts.speaking) this.stt.start(BCP47[this.lang]);
    }, 400);
  }

  private onBrowserFinal(text: string): void {
    if (Date.now() - this.tts.lastEndedAt < 400) return; // tail of Kiro's own voice
    if (this.tts.speaking && !this.bargedIn) {
      // Self-echo guard for browser STT: ignore text that matches what Kiro is saying.
      return;
    }
    const trigger = this.triggerFor();
    this.bargedIn = false;
    if (!trigger) return;
    if (trigger === "tap") this.tapUntil = 0;
    const recent = this.lastSegmentVoice && Date.now() - this.lastSegmentVoice.at < 4000 ? this.lastSegmentVoice : null;
    const meta = this.buildMeta(trigger, {
      durationMs: 0,
      speechMs: 0,
      noiseDb: Math.round((this.engine?.noiseDb ?? -60) * 10) / 10,
      snrDb: 20,
      capturedAt: new Date().toISOString(),
      voice: recent?.voice ?? null,
    });
    void this.sendText(text, meta);
  }

  /** Typed input or browser-STT text. */
  async sendText(text: string, metaOrTrigger: TurnMeta | Trigger = "typed"): Promise<void> {
    const meta = typeof metaOrTrigger === "string" ? this.buildMeta(metaOrTrigger, null) : metaOrTrigger;
    if (typeof metaOrTrigger === "string") meta.speaker = "shopkeeper";
    setState({ transcript: text });
    if (!navigator.onLine) {
      await this.enqueue(null, text, meta);
      return;
    }
    await this.run(() => api.turnText(text, meta), { wav: null, text, meta });
  }

  /** Serialise requests so turns arrive in order; queue offline on network failure. */
  private run(
    fn: () => Promise<TurnResponse>,
    offline?: { wav: Blob | null; text: string | null; meta: TurnMeta },
  ): Promise<void> {
    const p = this.inflight.then(async () => {
      setState({ micState: "processing" });
      try {
        const resp = await fn();
        this.handleResponse(resp);
      } catch (err) {
        if (err instanceof NetworkError && offline) {
          await this.enqueue(offline.wav, offline.text, offline.meta);
        } else if (err instanceof NetworkError) {
          toast("Server se connection nahi hai", "error");
        } else if (err instanceof ApiError) {
          if (err.status === 401 || err.status === 403) setState({ unauthorized: true });
          else toast(`Galti: ${err.message}`, "error");
          playSound("error");
        } else {
          toast("Kuch gadbad ho gayi", "error");
        }
      } finally {
        this.updateMicState();
      }
    });
    this.inflight = p.catch(() => undefined);
    return p;
  }

  /** Public wrapper for UI actions (confirm/cancel/undo/keypad) so they share sound/speech handling. */
  action(fn: () => Promise<TurnResponse>): Promise<void> {
    return this.run(fn);
  }

  handleResponse(resp: TurnResponse): void {
    applyTurn(resp);
    if (resp.status === "incomplete") {
      this.waitForContinuation(this.triggerFor() ?? "followup");
      return;
    }
    this.clearContinuation();
    playSound(resp.sound);
    if (resp.speak) {
      if (resp.speak_when_quiet || (this.mode === "counter" && resp.status !== "answer")) {
        this.deferred = resp.speak;
      } else {
        void this.tts.speak(resp.speak, this.lang);
      }
    }
    this.updateMicState();
  }

  private waitForContinuation(trigger: Trigger): void {
    this.awaitingContinuation = trigger === "wake" ? "followup" : trigger;
    if (this.continuationTimer) window.clearTimeout(this.continuationTimer);
    const wait = this.config?.vad.max_wait_ms ?? 2000;
    this.continuationTimer = window.setTimeout(() => {
      this.continuationTimer = null;
      if (this.engine?.speaking) return; // speech started: the next segment continues the turn
      this.awaitingContinuation = null;
      void this.run(() => api.flush());
    }, wait);
    this.updateMicState();
  }

  private clearContinuation(): void {
    this.awaitingContinuation = null;
    if (this.continuationTimer) window.clearTimeout(this.continuationTimer);
    this.continuationTimer = null;
  }

  private flushDeferredSpeech(): void {
    if (!this.deferred || this.tts.speaking) return;
    if (this.engine?.speaking) return;
    if (Date.now() - this.lastSpeechAt < QUIET_MS) return;
    const text = this.deferred;
    this.deferred = null;
    void this.tts.speak(text, this.lang);
  }

  speak(text: string): void {
    void this.tts.speak(text, this.lang);
  }

  // ---------- offline ----------

  private async enqueue(wav: Blob | null, text: string | null, meta: TurnMeta): Promise<void> {
    const queued: TurnMeta = { ...meta, offline_queued: true, trigger: "offline" };
    try {
      await offlineQueue.add({ wav, text, meta: queued, created: Date.now() });
      const n = await offlineQueue.count();
      setState({ offlinePending: n, online: false });
      toast("Offline: baad mein bhejenge", "warn");
    } catch {
      toast("Offline aur save nahi ho paya", "error");
    }
  }

  async drainOffline(): Promise<void> {
    if (this.draining) return;
    this.draining = true;
    try {
      const items = await offlineQueue.all();
      for (const item of items) {
        try {
          const resp = item.wav ? await api.turnAudio(item.wav, item.meta) : await api.turnText(item.text ?? "", item.meta);
          applyTurn(resp);
          if (item.id !== undefined) await offlineQueue.remove(item.id);
        } catch (err) {
          if (err instanceof NetworkError) break; // still offline
          if (item.id !== undefined) await offlineQueue.remove(item.id); // server rejected: don't loop forever
        }
        setState({ offlinePending: await offlineQueue.count() });
      }
      const left = await offlineQueue.count();
      setState({ offlinePending: left });
      if (items.length && left === 0) {
        toast("Offline entries 'Check karo' mein hain", "info", 5000);
        applySnapshot(await api.state());
      }
    } catch {
      /* IndexedDB unavailable */
    } finally {
      this.draining = false;
    }
  }
}

export const voice = new VoiceController();
