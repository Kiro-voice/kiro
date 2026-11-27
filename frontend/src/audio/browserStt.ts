// Fallback speech-to-text using the browser's Web Speech API (Chrome: webkitSpeechRecognition).
// Used only when the backend reports stt_provider === "browser" (no Wispr key configured).

interface RecognitionResult {
  isFinal: boolean;
  0: { transcript: string; confidence: number };
}
interface RecognitionEvent {
  resultIndex: number;
  results: ArrayLike<RecognitionResult>;
}
interface Recognition {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  maxAlternatives: number;
  onresult: ((e: RecognitionEvent) => void) | null;
  onerror: ((e: { error: string }) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
}
type RecognitionCtor = new () => Recognition;

function ctor(): RecognitionCtor | null {
  const w = window as unknown as { SpeechRecognition?: RecognitionCtor; webkitSpeechRecognition?: RecognitionCtor };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

export const browserSttSupported = (): boolean => ctor() !== null;

export class BrowserStt {
  private rec: Recognition | null = null;
  private active = false;
  private restartDelay = 250;

  constructor(
    private onFinal: (text: string, confidence: number) => void,
    private onInterim: (text: string) => void,
    private onFatal: (msg: string) => void,
  ) {}

  start(lang: string): void {
    const C = ctor();
    if (!C) {
      this.onFatal("Is browser mein speech recognition nahi hai");
      return;
    }
    this.stop();
    this.active = true;
    const rec = new C();
    rec.lang = lang;
    rec.continuous = true;
    rec.interimResults = true;
    rec.maxAlternatives = 1;
    rec.onresult = (e) => {
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const r = e.results[i];
        const text = r[0].transcript.trim();
        if (!text) continue;
        if (r.isFinal) this.onFinal(text, r[0].confidence || 0.7);
        else this.onInterim(text);
      }
      this.restartDelay = 250;
    };
    rec.onerror = (e) => {
      if (e.error === "not-allowed" || e.error === "service-not-allowed") {
        this.active = false;
        this.onFatal("Mic ki permission nahi mili");
      }
    };
    rec.onend = () => {
      if (!this.active) return;
      window.setTimeout(() => {
        if (!this.active) return;
        try {
          rec.start();
        } catch {
          /* already started */
        }
      }, this.restartDelay);
      this.restartDelay = Math.min(this.restartDelay * 2, 4000);
    };
    this.rec = rec;
    try {
      rec.start();
    } catch {
      /* already started */
    }
  }

  stop(): void {
    this.active = false;
    if (this.rec) {
      this.rec.onend = null;
      try {
        this.rec.abort();
      } catch {
        /* ignore */
      }
      this.rec = null;
    }
  }
}
