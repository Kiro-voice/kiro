// Streams the mic to the server at 16 kHz and shows everything that comes back.
const button = document.getElementById("toggle");
const statusLine = document.getElementById("status");
const level = document.getElementById("level");
const transcripts = document.getElementById("transcripts");
const logList = document.getElementById("log");

let socket, audioContext, stream, countdown;
let buffer = [];
let speaking = false;   // true while kiro's reply plays; mic audio is dropped then
let replyQueue = [];    // replies waiting to be played
let lastAt = 0;         // stream time of the latest server event, for browser log lines

button.onclick = () => (socket ? stop() : start());

async function start() {
  const { noise_suppression } = await (await fetch("/settings")).json();
  const browserCleans = noise_suppression === "browser"; // otherwise Python does it
  stream = await navigator.mediaDevices.getUserMedia({
    audio: {
      channelCount: 1,
      noiseSuppression: browserCleans,
      autoGainControl: browserCleans,
      echoCancellation: true, // always on: needs the speaker signal, which only the browser has
    },
  });
  audioContext = new AudioContext({ sampleRate: 16000 });
  await audioContext.audioWorklet.addModule("mic-worklet.js");
  const mic = new AudioWorkletNode(audioContext, "mic-capture");
  audioContext.createMediaStreamSource(stream).connect(mic);

  socket = new WebSocket(`ws://${location.host}/listen`);
  socket.binaryType = "arraybuffer";
  socket.onmessage = (msg) => show(JSON.parse(msg.data));
  socket.onclose = () => stop();

  // Send about every 100 ms (1600 samples), and show how loud the mic is.
  mic.port.onmessage = ({ data }) => {
    if (speaking) return; // kiro is talking: don't send its own voice back
    buffer.push(...data);
    if (buffer.length >= 1600 && socket.readyState === WebSocket.OPEN) {
      const loudness = Math.sqrt(buffer.reduce((sum, s) => sum + s * s, 0) / buffer.length);
      level.value = Math.min(1, loudness * 10);
      socket.send(Int16Array.from(buffer, (s) => Math.max(-1, Math.min(1, s)) * 32767).buffer);
      buffer = [];
    }
  };

  button.textContent = "Stop";
  setIdleStatus();
}

function stop() {
  socket?.close();
  stream?.getTracks().forEach((t) => t.stop());
  audioContext?.close();
  clearInterval(countdown);
  socket = audioContext = stream = null;
  buffer = [];
  replyQueue = [];
  level.value = 0;
  button.textContent = "Start";
  statusLine.textContent = "Stopped";
  statusLine.className = "";
}

function show(event) {
  if (event.at !== undefined) lastAt = event.at;
  if (event.type === "transcript") {
    addTranscript("You", event.text);
  } else if (event.type === "reply") {
    addTranscript("Kiro", event.text);
  } else if (event.type === "speech") {
    replyQueue.push(event.audio);
    if (!speaking) playNextReply();
  } else if (event.type === "wake") {
    chime();
    startCountdown(event.seconds);
  } else {
    addLog(event);
    if (event.stage === "window" && event.message.startsWith("closed")) setIdleStatus();
  }
}

function addTranscript(who, text) {
  const li = document.createElement("li");
  li.className = who.toLowerCase();
  li.textContent = `${who}: ${text}`;
  transcripts.prepend(li);
}

// Plays replies one at a time. The mic is paused until the last one finishes.
function playNextReply() {
  if (replyQueue.length === 0) {
    speaking = false;
    addLog({ at: lastAt, stage: "browser", message: "kiro finished speaking, mic on" });
    return;
  }
  if (!speaking) addLog({ at: lastAt, stage: "browser", message: "kiro speaking, mic paused" });
  speaking = true;
  buffer = [];
  const audio = new Audio(`data:audio/wav;base64,${replyQueue.shift()}`);
  audio.onended = playNextReply;
  audio.onerror = playNextReply;
  audio.play();
}

function addLog(event) {
  const li = document.createElement("li");
  li.className = event.stage.replace(" ", "-");
  li.textContent = `${event.at.toFixed(1)}s  [${event.stage}]  ${event.message}`;
  logList.prepend(li);
}

function setIdleStatus() {
  clearInterval(countdown);
  statusLine.textContent = "Listening… say “Kiro” to start";
  statusLine.className = "";
}

function startCountdown(seconds) {
  clearInterval(countdown);
  let left = seconds;
  // Paused while kiro speaks: the server's window clock also stops then, since no mic audio arrives.
  const tick = () => {
    statusLine.textContent = `Kiro is listening, ${left}s left`;
    statusLine.className = "awake";
    if (left <= 0) return setIdleStatus();
    if (!speaking) left--;
  };
  tick();
  countdown = setInterval(tick, 1000);
}

// Short two-note sound made in the browser, so no audio file is needed.
function chime() {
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
