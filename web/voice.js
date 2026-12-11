// Mic -> server streaming, and playback of kiro's streamed voice. No UI code here; the page passes callbacks.
//
//   onEvent(event)        every event from the server
//   onLevel(0..1)         how loud the mic is
//   onSpeaking(bool)      kiro started / finished speaking (the server then only listens for "Kiro", to stop it)
//   onBrowserLog(text)    log lines from the browser side
//   onClose()             the connection ended

export class VoiceConnection {
  constructor(callbacks) {
    this.on = callbacks;
    this.buffer = [];
    this.speaking = false;   // from kiro's first audio until its reply has finished playing
    this.playUntil = 0;      // player time when the last scheduled piece of audio ends
    this.replyEnded = true;  // the server has sent all of the current reply's audio
    this.sources = new Set(); // pieces of kiro's voice scheduled to play
    this.muted = false;       // after an interrupt: drop the stopped reply's leftover audio until the next turn
  }

  // echoCancellation: the browser's own (config browser_echo_cancellation); kiro's cleanup runs on the server either way
  async start(noiseSuppression, captureAudio = false, echoCancellation = false) {
    const browserCleans = noiseSuppression === "browser"; // otherwise the server cleans it
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        channelCount: 1,
        noiseSuppression: browserCleans,
        autoGainControl: browserCleans,
        echoCancellation: browserCleans || echoCancellation,
      },
    });
    this.mic = new AudioContext({ sampleRate: 16000 });
    this.player = new AudioContext();
    await this.mic.audioWorklet.addModule("/mic-worklet.js");
    const capture = new AudioWorkletNode(this.mic, "mic-capture");
    this.mic.createMediaStreamSource(this.stream).connect(capture);
    const mute = this.mic.createGain();
    mute.gain.value = 0;
    capture.connect(mute); mute.connect(this.mic.destination);

    const protocol = location.protocol === "https:" ? "wss" : "ws";
    const conversation = sessionStorage.getItem("kiro_conversation") || crypto.randomUUID();
    sessionStorage.setItem("kiro_conversation", conversation);
    this.socket = new WebSocket(`${protocol}://${location.host}/listen?capture_audio=${captureAudio ? 1 : 0}&conversation=${conversation}`);
    this.socket.onmessage = (msg) => this.handle(JSON.parse(msg.data));
    this.socket.onclose = () => this.on.onClose();

    // Send about every 100 ms (1600 samples), and report how loud the mic is. This carries on while kiro speaks,
    // so saying "Kiro" can stop it (echo cancellation keeps most of kiro's own voice out).
    capture.port.onmessage = ({ data }) => {
      this.buffer.push(...data);
      if (this.buffer.length >= 1600) this.sendBuffer();
    };
  }

  sendBuffer() {
    if (this.buffer.length === 0 || this.socket.readyState !== WebSocket.OPEN) return;
    const loudness = Math.sqrt(this.buffer.reduce((sum, s) => sum + s * s, 0) / this.buffer.length);
    this.on.onLevel(Math.min(1, loudness * 10));
    this.socket.send(Int16Array.from(this.buffer, (s) => Math.max(-1, Math.min(1, s)) * 32767).buffer);
    this.buffer = [];
  }

  // Talk key (holding Space): kiro takes speech without the wake word; letting go ends the turn right away.
  // Pressing it while kiro speaks stops kiro first.
  talk(holding) {
    if (this.socket?.readyState !== WebSocket.OPEN) return;
    if (holding && this.speaking) {
      this.stopSpeaking();
      this.socket.send(JSON.stringify({ type: "interrupt" }));
    }
    if (!holding) this.sendBuffer(); // send the last bit of speech before saying the key is released
    this.socket.send(JSON.stringify({ type: holding ? "talk_start" : "talk_end" }));
  }

  // Stops kiro's voice right away, and ignores the rest of that reply's audio.
  stopSpeaking() {
    this.muted = true;
    this.sources.forEach((source) => { source.onended = null; source.stop(); });
    this.sources.clear();
    this.playUntil = this.player.currentTime;
    this.replyEnded = true;
    if (this.speaking) this.setSpeaking(false);
  }

  stop() {
    if (this.socket) { this.socket.onclose = null; this.socket.onmessage = null; }
    this.socket?.close();
    this.stream?.getTracks().forEach((t) => t.stop());
    this.mic?.close();
    this.player?.close();
  }

  handle(event) {
    if (event.type === "audio") {
      if (!this.muted) this.play(event.audio, event.sample_rate);
    } else if (event.type === "interrupt") {
      this.stopSpeaking();
    } else if (event.type === "turn") {
      this.muted = false; // a new turn: its reply should play
    } else if (event.type === "reply_end") {
      this.replyEnded = true;
      this.checkFinishedSpeaking();
    }
    this.on.onEvent(event);
  }

  // Plays each piece of kiro's streamed voice right after the previous one (raw 16-bit samples, base64).
  // Kiro counts as speaking from the first piece until the server says the reply is done and the last piece has played.
  play(base64, sampleRate) {
    if (!this.speaking) this.setSpeaking(true);
    this.replyEnded = false;
    const samples = new Int16Array(Uint8Array.from(atob(base64), (c) => c.charCodeAt(0)).buffer);
    const piece = this.player.createBuffer(1, samples.length, sampleRate);
    piece.getChannelData(0).set(Float32Array.from(samples, (s) => s / 32768));
    const source = this.player.createBufferSource();
    source.buffer = piece;
    source.connect(this.player.destination);
    this.sources.add(source);
    source.onended = () => { this.sources.delete(source); this.checkFinishedSpeaking(); };
    this.playUntil = Math.max(this.playUntil, this.player.currentTime);
    source.start(this.playUntil);
    this.playUntil += piece.duration;
  }

  checkFinishedSpeaking() {
    if (this.speaking && this.replyEnded && this.player.currentTime >= this.playUntil - 0.05) {
      this.setSpeaking(false);
    }
  }

  setSpeaking(speaking) {
    this.speaking = speaking;
    if (this.socket?.readyState === WebSocket.OPEN) {
      this.sendBuffer(); // audio from before the change belongs to the old state
      this.socket.send(JSON.stringify({ type: "kiro_speaking", on: speaking }));
    }
    this.on.onBrowserLog(speaking ? "kiro speaking (say “Kiro” or hold Space to stop it)" : "kiro finished speaking");
    this.on.onSpeaking(speaking);
  }
}

// Short two-note sound made in the browser, so no audio file is needed.
export function chime() {
  const ctx = new AudioContext();
  [660, 880].forEach((freq, i) => {
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.frequency.value = freq;
    gain.gain.setValueAtTime(0.2, ctx.currentTime + i * 0.12);
    gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + i * 0.12 + 0.2);
    osc.connect(gain).connect(ctx.destination);
    osc.start(ctx.currentTime + i * 0.12);
    osc.stop(ctx.currentTime + i * 0.12 + 0.2);
  });
  setTimeout(() => ctx.close(), 600);
}
