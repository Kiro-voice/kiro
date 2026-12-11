import React, { useEffect, useRef, useState } from "https://esm.sh/react@18.3.1";
import htm from "https://esm.sh/htm@3.1.1";
import { pcmToWav } from "/audio.js";

const html = htm.bind(React.createElement);
const RATE = 16000;
const PROMPTS = {
  "English": ["My name is … and I run a small shop.", "Today I sold two packets of biscuits for twenty rupees.", "Please check today's sales and tell me what to restock."],
  "हिन्दी": ["मेरा नाम … है। मैं अपनी दुकान का हिसाब बोलकर रखता हूँ।", "आज मैंने दो पैकेट बिस्कुट बीस रुपये में बेचे।", "कल का उधार और आज की बिक्री दिखाओ।"],
  "ಕನ್ನಡ": ["ನನ್ನ ಹೆಸರು … . ನಾನು ಒಂದು ಚಿಕ್ಕ ಅಂಗಡಿ ನಡೆಸುತ್ತೇನೆ.", "ಇಂದು ಎರಡು ಬಿಸ್ಕತ್ ಪ್ಯಾಕೆಟ್ ಮಾರಿದ್ದೇನೆ.", "ಇಂದಿನ ಮಾರಾಟ ಮತ್ತು ಬಾಕಿ ಹಣದ ಲೆಕ್ಕ ತೋರಿಸು."],
  "தமிழ்": ["என் பெயர் … . நான் ஒரு சிறிய கடை நடத்துகிறேன்.", "இன்று இரண்டு பிஸ்கட் பாக்கெட்டுகள் விற்றேன்.", "இன்றைய விற்பனையையும் பாக்கித் தொகையையும் சொல்லுங்கள்."],
  "বাংলা": ["আমার নাম …। আমি একটি ছোট দোকান চালাই।", "আজ আমি দুই প্যাকেট বিস্কুট বিক্রি করেছি।", "আজকের বিক্রি আর বাকি টাকার হিসাব দেখাও।"],
};

class Recorder {
  constructor(onProgress) {
    this.onProgress = onProgress;
    this.chunks = [];
    this.length = 0;
  }

  async start() {
    this.stream = await navigator.mediaDevices.getUserMedia({ audio: {
      channelCount: 1, noiseSuppression: false, autoGainControl: false, echoCancellation: false,  // raw, like the live mic
    } });
    if (this.cancelled) { this.release(); return; }
    this.context = new AudioContext({ sampleRate: RATE });
    await this.context.audioWorklet.addModule("/mic-worklet.js");
    if (this.cancelled) return;
    this.node = new AudioWorkletNode(this.context, "mic-capture");
    this.node.port.onmessage = ({ data }) => {
      this.chunks.push(data);
      this.length += data.length;
      this.onProgress(Math.floor(this.length / this.context.sampleRate));
    };
    this.context.createMediaStreamSource(this.stream).connect(this.node);
    const mute = this.context.createGain();
    mute.gain.value = 0;
    this.node.connect(mute);
    mute.connect(this.context.destination);
    await this.context.resume();
  }

  release() {
    if (this.node) this.node.port.onmessage = null;
    this.node?.disconnect();
    this.stream?.getTracks().forEach((track) => track.stop());
    const context = this.context;
    this.context = null;
    if (context && context.state !== "closed") context.close();
  }

  cancel() { this.cancelled = true; this.release(); }

  async stop() {
    const rate = this.context.sampleRate;
    const samples = new Float32Array(this.length);
    let offset = 0;
    for (const chunk of this.chunks) { samples.set(chunk, offset); offset += chunk.length; }
    this.release();
    let audio = samples;
    if (rate !== RATE && samples.length) {
      const offline = new OfflineAudioContext(1, Math.ceil(samples.length * RATE / rate), RATE);
      const buffer = offline.createBuffer(1, samples.length, rate);
      buffer.copyToChannel(samples, 0);
      const source = offline.createBufferSource();
      source.buffer = buffer; source.connect(offline.destination); source.start();
      audio = (await offline.startRendering()).getChannelData(0);
    }
    return Int16Array.from(audio, (sample) => Math.round(Math.max(-1, Math.min(1, sample)) * 32767));
  }
}

export function Enrollment({ seconds, minimumSpeechSeconds, enrolled, onSaved, onClose }) {
  const [language, setLanguage] = useState("हिन्दी");
  const [phase, setPhase] = useState("ready");
  const [elapsed, setElapsed] = useState(0);
  const [error, setError] = useState("");
  const [audio, setAudio] = useState("");
  const dialog = useRef(null);
  const recorder = useRef(null), timer = useRef(null), preview = useRef(null), pcm = useRef(null), alive = useRef(true);
  useEffect(() => {
    dialog.current.showModal();
    return () => {
      alive.current = false;
      clearTimeout(timer.current);
      recorder.current?.cancel();
      if (preview.current) URL.revokeObjectURL(preview.current);
    };
  }, []);

  async function finish() {
    clearTimeout(timer.current);
    setPhase("processing");
    try {
      pcm.current = await recorder.current.stop();
      if (!alive.current) return;
      preview.current = URL.createObjectURL(pcmToWav(pcm.current, RATE));
      setAudio(preview.current); setPhase("preview");
    } catch (e) { if (alive.current) { setError(e.message); setPhase("ready"); } }
  }

  async function record() {
    if (preview.current) URL.revokeObjectURL(preview.current);
    setAudio(""); setElapsed(0); setError(""); setPhase("starting");
    recorder.current = new Recorder(setElapsed);
    try {
      await recorder.current.start();
      if (!alive.current) return;
      setPhase("recording");
      timer.current = setTimeout(finish, seconds * 1000);
    } catch (e) {
      recorder.current.cancel();
      if (alive.current) { setError(e.message); setPhase("ready"); }
    }
  }

  async function save() {
    setPhase("saving"); setError("");
    try {
      const response = await fetch("/voice/enroll", {
        method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: pcm.current.buffer,
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.detail || "Could not save the recording.");
      await onSaved();
      onClose();
    } catch (e) { if (alive.current) { setError(e.message); setPhase("preview"); } }
  }

  const busy = ["starting", "processing", "saving"].includes(phase);
  return html`<dialog ref=${dialog} class="enrollment-dialog panel" aria-labelledby="enrollment-title"
    onCancel=${(e) => { e.preventDefault(); if (phase !== "saving") onClose(); }}>
      <h2 id="enrollment-title">${enrolled ? "Record your voice again" : "Set up my voice"}</h2>
      <p>Speak naturally for about ${seconds} seconds in a quiet place. Only you should speak; turn off music.</p>
      <label>Suggested sentences in <select value=${language} onChange=${(e) => setLanguage(e.target.value)} disabled=${busy || phase === "recording"}>
        ${Object.keys(PROMPTS).map((name) => html`<option key=${name} value=${name}>${name}</option>`)}
      </select></label>
      <ol>${PROMPTS[language].map((sentence) => html`<li key=${sentence}>${sentence}</li>`)}</ol>
      <p class="hint">Read these, then say a few more shop sentences. You can mix languages as you normally do. At least ${minimumSpeechSeconds} seconds of speech is needed.</p>
      ${phase === "recording" && html`<p role="status">Recording… ${elapsed} / ${seconds}s</p>`}
      ${audio && html`<audio controls src=${audio}></audio>`}
      ${error && html`<p class="notice" role="alert">${error}</p>`}
      <div class="enrollment-actions">
        ${["ready", "preview"].includes(phase) && html`<button onClick=${record}>${audio ? "Record again" : "Start recording"}</button>`}
        ${phase === "recording" && html`<button onClick=${finish}>Stop recording</button>`}
        ${phase === "preview" && html`<button class="primary" onClick=${save}>Save my voice</button>`}
        ${busy && html`<span role="status">${phase === "starting" ? "Opening microphone…" : phase === "saving" ? "Saving…" : "Preparing playback…"}</span>`}
        <button onClick=${onClose} disabled=${phase === "saving"}>Cancel</button>
      </div>
      <p class="hint">This sets up voice isolation. It does not record a sale or change your accounts.</p>
  </dialog>`;
}
