// The developer page at /dev/, in React (loaded from a CDN, no build step; htm lets us write HTML-like markup in plain JS).
// Two tabs: Assistant (talk to kiro and watch each step of the pipeline) and Dashboard (the shop's records).
import React, { useCallback, useEffect, useRef, useState } from "https://esm.sh/react@18.3.1";
import { createRoot } from "https://esm.sh/react-dom@18.3.1/client?deps=react@18.3.1";
import htm from "https://esm.sh/htm@3.1.1";
import { AnimatePresence, motion } from "https://esm.sh/framer-motion@11.11.17?deps=react@18.3.1,react-dom@18.3.1";
import {
  AudioLines, Bot, BookOpen, Brain, CircleAlert, CircleCheck, ClipboardCheck, Ear, FileText, Hourglass, IndianRupee, Keyboard,
  Languages, LayoutDashboard, LoaderCircle, MessageSquare, Mic, MicOff, Package, PackageX, Receipt, RefreshCw, ScrollText,
  Terminal, Truck, Users, Volume2, Wallet, X,
} from "https://esm.sh/lucide-react@0.468.0?deps=react@18.3.1";
import { VoiceConnection, chime } from "/voice.js";  // shared with the main site at /
import { Enrollment } from "./enrollment.js";
import { StepInspection, useInspection } from "./inspection.js";

const html = htm.bind(React.createElement);
const short = (model) => model.split("/").pop();
const rupees = (n) => `₹${Number(n).toLocaleString("en-IN")}`;

// ---------------------------------------------------------------- pipeline steps

const STEPS = [
  { key: "cleanup", title: (s) => s?.noise_suppression === "voxlock" ? "Voice isolation" : "Noise reduction", color: "var(--teal)", icon: AudioLines,
    tech: (s) => ({ voxlock: "VoxLock", gtcrn: "GTCRN", browser: "Browser cleanup" })[s.noise_suppression] },
  { key: "silence", title: "Silence detector", color: "var(--purple)", icon: AudioLines, tech: () => "Silero VAD" },
  { key: "verification", title: "Owner verification", color: "var(--teal)", icon: Users,
    tech: (s) => s.speaker_verification ? "CAM++" : "Off" },
  { key: "stt", title: "Speech to text", color: "var(--orange)", icon: FileText, tech: (s) => `Sarvam ${s.stt_model}` },
  { key: "wake", title: "Wake word", color: "var(--blue)", icon: Ear, tech: () => "“Kiro” in the transcript" },
  { key: "turn", title: "Turn detector", color: "var(--yellow)", icon: Hourglass, tech: (s) => `indic-smart-turn ${s.turn_model}` },
  { key: "router", title: "Request routing", color: "var(--purple)", icon: Users, tech: (s) => s.router_model },
  { key: "agent", title: "Kiro agent", color: "var(--pink)", icon: Bot, tech: (s) => s.agent_models.map(short).join(" → ") },
  { key: "voice", title: "Reply", color: "var(--green)", icon: Volume2, tech: (s) => `Sarvam ${s.tts_model}` },
];
const LANGUAGE_NAMES = { "en-IN": "English", "bn-IN": "Bengali", "kn-IN": "Kannada", "ta-IN": "Tamil", "te-IN": "Telugu",
  "ml-IN": "Malayalam", "mr-IN": "Marathi", "gu-IN": "Gujarati", "pa-IN": "Punjabi", "od-IN": "Odia" };
const STATE_LABEL = { idle: "waiting", active: "working", done: "done", wait: "waiting", skip: "skipped", fail: "stopped" };

const freshPipeline = () => ({
  cleanup: { state: "idle", detail: "Waiting for microphone audio" },
  silence: { state: "idle", detail: "Waiting for speech" },
  verification: { state: "idle", detail: "Checks the complete speech clip before transcription" },
  stt: { state: "idle", detail: "Each piece of speech is transcribed" },
  wake: { state: "idle", detail: "Say “Kiro”, or hold Space" },
  turn: { state: "idle", detail: "Decides when you've finished" },
  router: { state: "idle", detail: "Chooses the specialists needed for your request" },
  agent: { state: "idle", detail: "Understands the sentence and calls tools" },
  voice: { state: "idle", detail: "Speaks kiro's answer" },
  tools: [], backup: null, readback: false, chance: null, translation: null,
});

const msAfter = (message) => message.match(/\((\d+) ms after the turn ended\)/)?.[1];
const ms = (n) => (n >= 1000 ? `${(n / 1000).toFixed(1)} s` : `${n} ms`);

// What Prism read the turn as, when it isn't simply a new request
const TURNS = { yes: "Yes to the read-back: code saves", yes_and_more: "Yes plus a new request: code saves, then",
  no: "No to the read-back: code cancels", wait: "Hold it for later: code parks it", repeat: "Read it out again",
  undo: "Undo the last entry: code removes it", acknowledge: "Just an acknowledgement: no reply",
  unclear: "Unclear reply to the read-back: read out again",
  change: "A correction to the read-back:", answer: "An answer to kiro's question:" };

// Deliveries and the owner's stock counts, newest first
const stockLog = (data) => [...data.deliveries, ...(data.stock_counts || [])].sort((a, b) => (a.at < b.at ? 1 : -1));

// Each server event moves the steps along.
function step(p, event) {
  const set = (key, change) => ({ ...p, [key]: { ...p[key], ...change } });
  if (event.type === "inspection") {
    const result = event.result;
    let detail = result.transcript || result.reason || result.action || result.error || result.decision;
    if (event.stage === "cleanup") detail = `${event.model} output ready`;
    if (event.stage === "silence") detail = `${result.speech_seconds.toFixed(2)}s of speech selected`;
    if (event.stage === "verification" && result.score != null) detail = `${result.reason} · ${result.score.toFixed(2)} / ${result.threshold.toFixed(2)}`;
    const next = set(event.stage, { state: event.state, detail, model: event.model,
      meta: event.elapsed_ms !== undefined ? ms(event.elapsed_ms) : undefined });
    return event.stage === "turn" ? { ...next, chance: result.probability ?? null } : next;
  }
  if (event.type === "transaction") return { ...p,
    // a reply to a confirmation was read by Prism (route event); undo and acknowledgements need no model
    router: p.router.turn ? p.router : { state: "done", model: "Python", detail: event.result.status },
    agent: { state: "done", model: "Python", detail: event.result.status },
    tools: [...p.tools, { name: "transaction", result: event.result }] };
  if (event.type === "model") return set("agent", { model: event.model });
  if (event.type === "route") return set("router", { state: "done", model: event.model, turn: event.turn,
    detail: event.not_for_kiro ? "Not meant for Kiro: no reply"
      : TURNS[event.turn] ? (TURNS[event.turn].endsWith(":") || event.turn === "yes_and_more"
        ? `${TURNS[event.turn]} ${event.specialists.join(" → ")}` : TURNS[event.turn])
      : event.not_for_kiro || (event.off_topic && event.addressed === false) ? "Not meant for Kiro: no reply"
      : event.off_topic ? "Not about the shop: fixed reply" : event.uncertain ? "Unclear request: clarification needed" : event.specialists.join(" → "), meta: ms(event.elapsed_ms) });
  if (event.type === "specialist") return set("agent", { state: "active", model: event.model,
    detail: `${event.name}: ${event.tools.join(", ") || "no tools"}` });
  if (event.type === "transcript") return set("stt", { state: "done", detail: `“${event.text}”` });
  if (event.type === "turn") {
    return { ...p, turn: { ...p.turn, state: "done" }, router: { state: "active", detail: "Choosing specialists…" },
      agent: { state: "idle", detail: "Waiting for routing" },
      voice: { state: "idle", detail: "Speaks kiro's answer" }, tools: [], backup: null, readback: false, translation: null };
  }
  if (event.type === "tool") {
    let result;
    try { result = JSON.parse(event.result); } catch { result = { raw: event.result }; }
    const tools = [...p.tools];
    const i = tools.findIndex((t) => t.name === event.name && !t.result);
    if (i >= 0) tools[i] = { ...tools[i], result }; else tools.push({ name: event.name, result });
    return { ...p, tools, agent: { ...p.agent, detail: "Got the tool result" } };
  }
  if (event.type === "reply" && !event.instant) return set("voice", { state: "active", detail: event.text });
  if (event.type === "interrupt") {
    return { ...p, voice: { state: "fail", detail: `Stopped: ${event.reason}` },
      agent: p.agent.state === "active" ? { ...p.agent, state: "done" } : p.agent };
  }
  if (event.type === "reply_end") {
    const next = p.agent.state === "fail" ? p : set("agent", { state: "done" });
    return { ...next, voice: { ...next.voice, state: next.voice.state === "idle" ? "idle" : "done" } };
  }
  if (event.type !== "log") return p;

  const m = event.message;
  switch (event.stage) {
    case "silence model":
      if (m === "voice detected") return set("silence", { state: "active", detail: "Hearing speech" });
      if (m === "silence") return set("silence", { state: "idle", detail: "Silence" });
      if (m.startsWith("piece of speech ended")) {
        const secs = m.match(/([\d.]+)s/)?.[1];
        return { ...set("silence", { state: "done", detail: `Speech piece ended`, meta: secs && `${secs} s` }),
          stt: { state: "active", detail: "Transcribing…" } };
      }
      return p;
    case "talk key":
      if (m.startsWith("held")) return set("wake", { state: "skip", detail: "Space held: no wake word needed" });
      if (m === "nothing heard") return set("silence", { state: "idle", detail: "Nothing heard" });
      return p;
    case "wake check": {
      const heard = m.match(/heard “(.*)” in (\d+) ms/);
      if (heard) {
        return { ...set("stt", { state: "done", detail: `“${heard[1]}”`, meta: ms(+heard[2]) }),
          wake: { state: "active", detail: "Looking for “Kiro”…" } };
      }
      if (m.startsWith("no wake word")) return set("wake", { state: "fail", detail: "No “Kiro”: ignored" });
      if (m.startsWith("no “Kiro”, kiro keeps talking")) return set("wake", { state: "idle", detail: "Say “Kiro” to stop kiro" });
      const found = m.match(/wake word “(.*)” found/);
      if (found) return set("wake", { state: "done", detail: `Heard “${found[1]}”, listening` });
      return p;
    }
    case "window":
      if (m.startsWith("closed")) return set("wake", { state: "idle", detail: "Stopped listening: say “Kiro” again" });
      if (m.startsWith("open, no wake word")) return set("wake", { state: "skip", detail: "Already listening: no wake word needed" });
      return p;
    case "transcript": {
      const took = m.match(/took (\d+) ms/)?.[1];
      return took ? set("stt", { state: "done", meta: ms(+took) }) : p;
    }
    case "turn": {
      const chance = m.match(/finished chance ([\d.]+) \(took (\d+) ms\)/);
      if (chance) return { ...set("turn", { state: "active", detail: "Checking if you've finished", meta: ms(+chance[2]) }), chance: +chance[1] };
      if (m.startsWith("sounds finished")) return set("turn", { state: "active", detail: "Sounds finished: replying if you stay quiet" });
      if (m.startsWith("you kept talking")) return set("turn", { state: "wait", detail: "You kept talking: the turn continues" });
      if (m.startsWith("sounds unfinished")) return set("turn", { state: "wait", detail: "Sounds unfinished: waiting for more" });
      if (m.startsWith("only the wake word so far")) return { ...set("turn", { state: "wait", detail: "Only “Kiro” so far: waiting for the sentence" }), chance: null };
      if (m.startsWith("talk key held")) return { ...set("turn", { state: "wait", detail: "Space held: ends when you let go" }), chance: null };
      if (m.includes("with only the wake word")) return set("turn", { state: "fail", detail: "Only the wake word: nothing sent" });
      if (m.startsWith("turn ended:")) {
        const reason = m.replace("turn ended: ", "");
        return set("turn", { state: "done", detail: reason.includes("sounds finished") ? "You've finished speaking" : `Turn ended: ${reason}` });
      }
      return p;
    }
    case "agent": {
      const asked = m.match(/asked for tool (.+?) \(/);
      if (asked) {
        const names = asked[1].split(", ");
        return { ...set("agent", { state: "active", detail: `Calling ${names.join(", ")}`, meta: `at ${ms(+msAfter(m))}` }),
          tools: [...p.tools, ...names.map((name) => ({ name, result: null }))] };
      }
      const backup = m.match(/backup model (\S+) answered/);
      if (backup) return { ...p, backup: short(backup[1]) };
      if (m.startsWith("saved; read-back")) return { ...set("agent", { detail: "Saved: read-back made from the result, no 2nd model call" }), readback: true };
      if (m.startsWith("reply started")) return set("voice", { state: "active", detail: "Speaking…", meta: `at ${ms(+msAfter(m))}` });
      if (m.startsWith("reply finished")) return set("agent", { state: "done" });
      return p;
    }
    case "language": { // agent/reply.py: the Hindi reply translated into the owner's chosen language
      const name = LANGUAGE_NAMES[m.split(":")[0]] || m.split(":")[0];
      return { ...p, translation: m.includes("spoken in Hindi") ? { failed: true, text: `${name} failed: spoken in Hindi` }
                                                                 : { failed: false, text: `Hindi → ${name}, numbers checked` } };
    }
    case "error":
      return set("agent", { state: "fail", detail: m });
    default:
      return p;
  }
}

// ---------------------------------------------------------------- app

function App() {
  const [tab, setTab] = useState(location.hash === "#dashboard" ? "dashboard" : "assistant");
  const [settings, setSettings] = useState(null);
  const [running, setRunning] = useState(false);
  const [level, setLevel] = useState(0);
  const [speaking, setSpeaking] = useState(false);
  const [holding, setHolding] = useState(false);       // Space held: talking without the wake word
  const [thinking, setThinking] = useState(false);     // a turn went to the agent, no reply yet
  const [awake, setAwake] = useState(false);           // listening (wake word heard)
  const [chat, setChat] = useState([]);                // {who: "you" | "kiro", text, instant, open}
  const [hearing, setHearing] = useState([]);          // transcripts of the turn still being spoken
  const [logs, setLogs] = useState([]);                // raw log, newest first
  const [pipeline, setPipeline] = useState(freshPipeline);
  const [dbVersion, setDbVersion] = useState(0);       // goes up whenever kiro saves something
  const [notice, setNotice] = useState("");             // short hint, e.g. Space pressed with the mic off
  const [showLog, setShowLog] = useState(false);
  const [enrolling, setEnrolling] = useState(false);
  const [captureAudio, setCaptureAudio] = useState(true);
  const [confirmDelete, setConfirmDelete] = useState(false); // first click on "Delete voice" asks for a second
  const inspection = useInspection(captureAudio, settings?.tts_model);

  const connection = useRef(null);
  const runningNow = useRef(false);
  const voiceOffNow = useRef(false); // no API keys or model files on the server: the mic can't be used
  const enrollingNow = useRef(false);
  const lastAt = useRef(0); // stream time of the latest server event, for browser log lines

  const refreshSettings = useCallback(async () => {
    const response = await fetch("/settings");
    if (!response.ok) throw new Error("Could not load voice settings.");
    const current = await response.json();
    voiceOffNow.current = !current.voice_ready;
    setSettings(current);
    return current;
  }, []);
  useEffect(() => { refreshSettings().catch((e) => setNotice(e.message)); }, [refreshSettings]);
  const voiceOff = settings && !settings.voice_ready;
  useEffect(() => {
    const onHash = () => setTab(location.hash === "#dashboard" ? "dashboard" : "assistant");
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  const openTab = (name) => { location.hash = name === "dashboard" ? "dashboard" : ""; setTab(name); };

  // Hold Space to talk without saying "Kiro"; letting go sends the turn. Works on both tabs.
  // Always handled by the page (capture phase), so Space never scrolls or clicks the focused button.
  useEffect(() => {
    let held = false;
    let noticeTimer;
    const release = () => {
      if (!held) return;
      held = false;
      setHolding(false);
      connection.current?.talk(false);
    };
    const down = (e) => {
      if (e.code !== "Space") return;
      if (enrollingNow.current) return;
      e.preventDefault();
      if (e.repeat || held) return;
      if (!runningNow.current) {
        setNotice(voiceOffNow.current ? "Voice is off on this server (see above)" : "Turn the mic on first: click the mic button");
        clearTimeout(noticeTimer);
        noticeTimer = setTimeout(() => setNotice(""), 2500);
        return;
      }
      held = true;
      setHolding(true);
      connection.current?.talk(true);
    };
    const up = (e) => {
      if (e.code !== "Space") return;
      if (!enrollingNow.current) e.preventDefault();
      release();
    };
    window.addEventListener("keydown", down, true);
    window.addEventListener("keyup", up, true);
    window.addEventListener("blur", release); // switching windows while holding counts as letting go
    return () => {
      window.removeEventListener("keydown", down, true);
      window.removeEventListener("keyup", up, true);
      window.removeEventListener("blur", release);
    };
  }, []);

  const addLog = (entry) => setLogs((l) => [entry, ...l].slice(0, 600));

  function handle(event) {
    inspection.receive(event);
    if (event.at !== undefined) lastAt.current = event.at;
    setPipeline((p) => step(p, event));
    switch (event.type) {
      case "transcript":
        setHearing((h) => [...h, event.text]);
        break;
      case "turn":
        setHearing([]);
        setChat((c) => [...c, { who: "you", text: event.text }]);
        setThinking(true);
        break;
      case "reply":
        if (!event.instant) setThinking(false); // after an instant reply, keep the dots until the real reply
        setChat((c) => {
          const last = c[c.length - 1];
          if (!event.instant && last?.who === "kiro" && last.open && !last.instant) {
            return [...c.slice(0, -1), { ...last, text: `${last.text} ${event.text}` }];
          }
          return [...c, { who: "kiro", text: event.text, instant: !!event.instant, open: true }];
        });
        break;
      case "reply_end":
        setThinking(false);
        setChat((c) => c.map((m) => ({ ...m, open: false })));
        break;
      case "interrupt":
        setThinking(false);
        setChat((c) => c.map((m) => (m.who === "kiro" && m.open ? { ...m, open: false, stopped: true } : m)));
        break;
      case "transaction":
        if (["saved", "undone"].includes(event.result.status)) setDbVersion((v) => v + 1);
        addLog({ at: event.at, stage: "transaction", message: `${event.result.status}: ${event.result.question ||
          (event.result.status === "acknowledged" ? "just an acknowledgement, nothing to answer: no reply" : "ledger updated atomically")}` });
        break;
      case "tool":
        if (event.result.includes('"status": "saved"')) setDbVersion((v) => v + 1);
        break;
      case "route":
        addLog({ at: event.at, stage: "router", message: `${event.model}: ${event.specialists.join(", ")} (${event.elapsed_ms} ms), primary=${event.primary || "unknown"}; ${Object.entries(event.probabilities).map(([name, probability]) => `${name}=${probability.toFixed(2)}`).join(", ")}` });
        break;
      case "specialist":
        addLog({ at: event.at, stage: "agent", message: `${event.name}: ${event.tools.join(", ") || "no tools"}` });
        break;
      case "usage":
        addLog({ at: event.at, stage: "usage", message: `${event.model}: ${event.input_tokens} input, ${event.output_tokens} output tokens` });
        break;
      case "validation":
        addLog({ at: event.at, stage: "validation", message: `${event.tool}: ${event.direction}, ${event.probability.toFixed(2)}, ${event.accepted ? "allowed" : "blocked"}` });
        break;
      case "wake":
        chime();
        setAwake(true);
        break;
      case "log":
        addLog(event);
        if (event.stage === "window" && event.message.startsWith("closed")) setAwake(false);
        if (event.stage === "window" && event.message.startsWith("open after")) setAwake(true);
        break;
    }
  }

  async function start() {
    const current = await refreshSettings();
    if (!current.voice_ready) { setNotice(current.voice_missing.join(" · ")); return; }
    document.querySelectorAll("audio").forEach((player) => player.pause());
    inspection.reset();
    setChat([]); setHearing([]); setLogs([]); setAwake(false); setThinking(false); setPipeline(freshPipeline());
    connection.current = new VoiceConnection({
      onEvent: handle,
      onLevel: setLevel,
      onSpeaking: (s) => {
        setSpeaking(s);
        if (!s) setPipeline((p) => (p.voice.state === "active" ? { ...p, voice: { ...p.voice, state: "done" } } : p));
      },
      onBrowserLog: (message) => addLog({ at: lastAt.current, stage: "browser", message }),
      onClose: stop,
    });
    await connection.current.start(current.noise_suppression, captureAudio, current.browser_echo_cancellation);
    runningNow.current = true;
    setRunning(true);
  }

  function stop() {
    inspection.finishAudio();
    connection.current?.stop();
    connection.current = null;
    runningNow.current = false;
    setRunning(false); setSpeaking(false); setHolding(false); setThinking(false); setAwake(false); setLevel(0);
  }

  const toggle = async (e) => {
    e.currentTarget.blur();
    try { running ? stop() : await start(); }
    catch (error) { stop(); setNotice(error.message); }
  };
  function openEnrollment() {
    document.querySelectorAll("audio").forEach((player) => player.pause());
    stop(); enrollingNow.current = true; setEnrolling(true);
  }
  function closeEnrollment() {
    enrollingNow.current = false; setEnrolling(false);
  }
  // Deleting the voice doesn't stop the mic: the server switches the running session to GTCRN on its own.
  async function deleteVoice() {
    if (!confirmDelete) {
      setConfirmDelete(true);
      setTimeout(() => setConfirmDelete(false), 4000);
      return;
    }
    setConfirmDelete(false);
    try {
      const response = await fetch("/voice/enroll", { method: "DELETE" });
      if (!response.ok) throw new Error((await response.json()).detail || "Could not delete the saved voice.");
      await refreshSettings();
      setNotice("Voice deleted. Background voices are no longer filtered; using GTCRN noise reduction.");
    } catch (error) {
      setNotice(error.message);
    }
  }
  const status = voiceOff ? ["Voice is off", "off"]
    : !running ? ["Mic off", "off"]
    : speaking ? ["Kiro is speaking", "speaking"]
    : holding ? ["Talking… let go of Space to send", "holding"]
    : thinking ? ["Kiro is thinking…", "thinking"]
    : awake ? ["Listening, just talk", "awake"]
    : ["Say “Kiro” or hold Space", "idle"];

  return html`
    <div class="app">
      <header>
        <div class="brand"><h1>kiro</h1><span>voice bookkeeping for kirana shops</span></div>
        <nav class="tabs">
          <button class=${`tab ${tab === "assistant" ? "on" : ""}`} onClick=${() => openTab("assistant")}><${Mic} size=${15} /> Assistant</button>
          <button class=${`tab ${tab === "dashboard" ? "on" : ""}`} onClick=${() => openTab("dashboard")}><${LayoutDashboard} size=${15} /> Dashboard</button>
        </nav>
        <div class="header-right">
          <span class=${`pill ${status[1]}`}><span class="dot"></span>${status[0]}</span>
          ${tab === "dashboard" && html`
            <button class=${`mini-mic ${running ? "on" : ""}`} disabled=${!settings || voiceOff || enrolling} onClick=${toggle} title=${running ? "Stop listening" : "Start listening"}>
              <${running ? Mic : MicOff} size=${16} />
            </button>`}
        </div>
      </header>

      ${tab === "assistant" ? html`
        <div class="assistant">
          <div class="left">
            <section class="panel mic-card">
              <button
                class=${`mic ${running ? "on" : ""} ${holding ? "holding" : ""} ${speaking ? "speaking" : ""}`}
                style=${running && !speaking ? { boxShadow: `0 0 0 ${6 + level * 26}px var(--ring)` } : {}}
                disabled=${!settings || voiceOff || enrolling} onClick=${toggle} title=${running ? "Stop listening" : "Start listening"}
              >
                <${running ? Mic : MicOff} size=${34} strokeWidth=${1.8} />
              </button>
              <div class="mic-text">
                <span class=${`status ${status[1]}`}>${status[0]}</span>
                ${notice && html`<span class="notice">${notice}</span>`}
                ${voiceOff && html`<span class="notice">Missing: ${settings.voice_missing.join(" · ")}. The dashboard still works.</span>`}
                ${!voiceOff && html`<span class="hint">${speaking
                  ? html`Say “Kiro” or hold <kbd>Space</kbd> to stop kiro`
                  : html`${running ? "Click the mic to stop" : "Click the mic to start"} · <${Keyboard} size=${13} /> Hold <kbd>Space</kbd> to talk without “Kiro”`}</span>`}
              </div>
            </section>
            <div class="voice-setup">
              <span>${settings?.voice_enrolled ? "Your voice is saved" : "Set up your voice to reduce background voices"}</span>
              <span class="voice-actions">
                <button onClick=${openEnrollment} disabled=${!settings}>${settings?.voice_enrolled ? "Record again" : "Set up my voice"}</button>
                ${settings?.voice_enrolled && html`<button class=${`danger ${confirmDelete ? "confirm" : ""}`} onClick=${deleteVoice}>
                  ${confirmDelete ? "Click again to delete" : "Delete voice"}</button>`}
              </span>
            </div>
            <${Conversation} chat=${chat} hearing=${hearing} thinking=${thinking} />
          </div>
          <${Pipeline} pipeline=${pipeline} settings=${settings} level=${level} running=${running} speaking=${speaking}
            inspection=${inspection} captureAudio=${captureAudio} onCaptureAudio=${setCaptureAudio} onPreview=${stop} onShowLog=${() => setShowLog(true)} />
        </div>` : html`<${Dashboard} dbVersion=${dbVersion} />`}

      <${AnimatePresence}>
        ${showLog && html`<${RawLog} key="log" logs=${logs} onClose=${() => setShowLog(false)} />`}
      <//>
      ${enrolling && html`<${Enrollment} seconds=${settings.enrollment_seconds} minimumSpeechSeconds=${settings.enrollment_min_speech_seconds} enrolled=${settings.voice_enrolled}
        onSaved=${async () => { await refreshSettings(); setNotice("Voice saved. Ready to listen."); }} onClose=${closeEnrollment} />`}
    </div>
  `;
}

// ---------------------------------------------------------------- assistant pieces

function Conversation({ chat, hearing, thinking }) {
  const bottom = useRef(null);
  useEffect(() => { bottom.current?.scrollIntoView({ block: "nearest" }); }, [chat, hearing, thinking]);
  const appear = { initial: { opacity: 0, y: 10 }, animate: { opacity: 1, y: 0 }, transition: { duration: 0.25 } };
  return html`
    <section class="panel chat-panel">
      <div class="panel-head"><${MessageSquare} size=${16} /> Conversation</div>
      <div class="chat">
        ${chat.length === 0 && hearing.length === 0 && html`<p class="empty">Click the mic, then say “Kiro” and talk, or hold Space.</p>`}
        ${chat.map((m, i) => html`
          <${motion.div} key=${i} ...${appear} className=${`bubble ${m.who} ${m.instant ? "instant" : ""} ${m.stopped ? "stopped" : ""}`}>
            <span class="who">${m.who === "you" ? "You" : m.instant ? "Kiro (instant)" : m.stopped ? "Kiro (stopped)" : "Kiro"}</span>
            ${m.text}
          <//>`)}
        ${hearing.length > 0 && html`
          <div class="bubble you hearing"><span class="who">You (still talking…)</span>${hearing.join(" ")}</div>`}
        ${thinking && html`<div class="bubble kiro"><span class="who">Kiro</span><span class="dots"><i></i><i></i><i></i></span></div>`}
        <div ref=${bottom}></div>
      </div>
    </section>
  `;
}

function Pipeline({ pipeline, settings, level, running, speaking, inspection, captureAudio, onCaptureAudio, onPreview, onShowLog }) {
  return html`
    <section class="panel pipeline-panel">
      <div class="panel-head">
        <${AudioLines} size=${16} /> How kiro hears and answers
        <span class="grow"></span>
        <button class="ghost" onClick=${onShowLog}><${Terminal} size=${13} /> Raw log</button>
      </div>
      <div class="inspection-toolbar">
        <label><input type="checkbox" checked=${captureAudio} disabled=${running} onChange=${(e) => onCaptureAudio(e.target.checked)} /> Audio previews</label>
        ${inspection.clips.length > 0 && html`<label>Inspect speech
          <select value=${inspection.selectedId && inspection.clips.some((c) => String(c.id) === inspection.selectedId) ? inspection.selectedId : ""}
            onChange=${(e) => inspection.setSelectedId(e.target.value)}>
            <option value="">Latest completed clip</option>
            ${inspection.clips.map((clip) => html`<option key=${clip.id} value=${String(clip.id)}>Clip ${clip.id} · ${(clip.stages.silence?.result.speech_seconds || 0).toFixed(1)}s</option>`)}
          </select>
        </label>`}
        <span>Last 5 clips stay in this browser. Playing a preview stops listening.</span>
      </div>
      <div class="stages">
        ${STEPS.map((s, i) => {
          const data = pipeline[s.key];
          let state = data.state;
          if (s.key === "voice" && speaking) state = "active";
          const next = STEPS[i + 1] && pipeline[STEPS[i + 1].key].state;
          const flowing = state === "done" && (next === "active" || next === "wait");
          return html`
            <div key=${s.key} data-stage=${s.key} class=${`stage ${state} ${flowing ? "flow" : ""}`} style=${{ "--c": s.color }}>
              <div class="node"><${s.icon} size=${19} /></div>
              <div class="stage-body">
                <div class="stage-top">
                  <span class="stage-title">${typeof s.title === "function" ? s.title(settings) : s.title}</span>
                  <span class="stage-tech">${data.model || (settings ? s.tech(settings) : "")}</span>
                  ${s.key === "agent" && pipeline.backup && html`<span class="badge">backup: ${pipeline.backup}</span>`}
                  ${s.key === "agent" && pipeline.readback && html`<span class="badge teal">1 model call</span>`}
                  ${s.key === "voice" && pipeline.translation && html`<span class=${`badge ${pipeline.translation.failed ? "" : "teal"}`}>${pipeline.translation.text}</span>`}
                  <span class="stage-state">${STATE_LABEL[state]}</span>
                </div>
                <div class="stage-detail">
                  ${s.key === "silence" && running && html`<${Levels} level=${level} />`}
                  <${AnimatePresence} mode="wait" initial=${false}>
                    <${motion.span} key=${data.detail} className="text" initial=${{ opacity: 0, x: -6 }} animate=${{ opacity: 1, x: 0 }} exit=${{ opacity: 0 }} transition=${{ duration: 0.18 }}>
                      ${data.detail}
                    <//>
                  <//>
                  ${s.key === "turn" && pipeline.chance !== null && html`
                    <span class="gauge" title=${`Finished threshold: ${settings.turn_finished_above}`}><b style=${{ width: `${pipeline.chance * 100}%` }}></b><i style=${{ left: `${settings.turn_finished_above * 100}%` }}></i></span>
                    <span class="meta">${pipeline.chance.toFixed(2)}</span>`}
                  ${data.meta && html`<span class="meta">${data.meta}</span>`}
                </div>
                ${s.key === "agent" && pipeline.tools.length > 0 && html`
                  <div class="tools">
                    <${AnimatePresence} initial=${false}>
                      ${pipeline.tools.map((t, j) => html`<${ToolCard} key=${`${t.name}-${j}`} call=${t} />`)}
                    <//>
                  </div>`}
                <${StepInspection} clip=${inspection.selected} stage=${s.key} onPreview=${onPreview} />
              </div>
            </div>`;
        })}
      </div>
    </section>
  `;
}

function Levels({ level }) {
  const bars = [0.5, 0.8, 1, 0.75, 0.45];
  return html`<span class="levels">${bars.map((b, i) => html`<i key=${i} style=${{ height: `${3 + Math.min(1, level * 1.6) * 13 * b}px` }}></i>`)}</span>`;
}

const TOOL_NAMES = {
  record_bill: "Record bill", record_delivery: "Receive stock", transaction: "Confirmation / undo",
  stock_in: "Stock in", record_sale: "Record sale", add_udhaar: "Add udhaar", udhaar_paid: "Udhaar paid back",
  add_customer: "New customer", add_item: "New item", update_price: "Change price", correct_entry: "Fix an entry",
  check_stock: "Check stock", restock_list: "Restock list", udhaar_list: "Udhaar list", today_sales: "Today's sales",
  today_summary: "Today's summary",
};
const PAY = { cash: "cash", upi: "UPI", udhaar: "udhaar" };

// The few facts worth showing from a tool result, as short chips.
function facts(r) {
  if (!r) return [];
  const out = [];
  const add = (text, kind) => text !== null && text !== undefined && text !== "" && out.push([String(text), kind]);
  if (r.status === "pending_confirmation") {
    add("Awaiting your confirmation", "warn"); add(r.question);
    (r.risks || []).forEach((risk) => add(risk, "warn"));
    return out;
  }
  if (r.status === "not_saved" || r.status === "not_found") {
    add(r.question || r.reason, "warn");
    (r.why || []).forEach((w) => add(w.replaceAll("_", " "), "warn"));
    add(r.name || r.item);
    if (r.total !== undefined) add(rupees(r.total));
    return out;
  }
  if (r.question) add(r.question);
  switch (r.type) {
    case "bill": case "delivery": add(r.summary); add(`${r.entries.length} entries`); break;
    case "confirmation": add(`${r.entries.length} confirmed transactions`); break;
    case "sale":
      add(`${r.item} × ${r.quantity} ${r.unit}`); add(rupees(r.total));
      add(r.udhaar_amount ? (r.paid_now ? `${rupees(r.udhaar_amount)} udhaar + ${PAY[r.payment_mode]}` : "udhaar") : PAY[r.payment_mode]);
      add(r.customer); if (r.customer_owes_now !== undefined) add(`owes ${rupees(r.customer_owes_now)}`);
      add(`stock ${r.stock_now}`, "dim"); add(r.entry_id, "dim"); break;
    case "stock_in": add(`${r.item} +${r.quantity} ${r.unit}`); add(`stock ${r.stock_now}`); add(r.entry_id, "dim"); break;
    case "udhaar_given": case "udhaar_paid":
      add(r.customer); add(rupees(r.amount)); add(`owes ${rupees(r.customer_owes_now)}`); add(r.entry_id, "dim"); break;
    case "price_change": add(r.item); add(`${rupees(r.old_price)} → ${rupees(r.new_price)}`); break;
    case "correction":
      add(r.entry_id, "dim"); add(r.item || r.customer);
      add(r.removed ? "removed" : r.udhaar_kind ? `${rupees(r.old_amount)} → ${rupees(r.new_amount)}` : `${r.old_quantity} → ${r.new_quantity} ${r.unit}`);
      if (r.customer_owes_now !== undefined) add(`owes ${rupees(r.customer_owes_now)}`); break;
    case "new_customer": add(r.customer); break;
    case "new_item": add(`${r.item}, ${rupees(r.price)}/${r.unit}`); break;
    default:
      if (r.sales) { add(`${r.sales.length} sales`); break; }
      if (r.pending) { add(`${r.pending.length} owe`); add(`total ${rupees(r.total)}`); break; }
      if (r.customer && r.owes !== undefined) { add(r.customer); add(`owes ${rupees(r.owes)}`); break; }
      if (r.sales_total !== undefined) { add(`${r.sales_count} sales`); add(rupees(r.sales_total)); break; }
      if (r.items && r.items[0]?.order !== undefined) { r.items.forEach((i) => add(`${i.item}: order ${i.order}`)); if (!r.items.length) add("nothing to order"); break; }
      if (r.items) { add(`${r.items.length} items`); add(`${(r.low_stock || []).length} low`, (r.low_stock || []).length ? "warn" : ""); break; }
      if (r.item && r.stock !== undefined) { add(r.item); add(`${r.stock} ${r.unit} left`); add(rupees(r.price)); }
  }
  (r.alerts || []).forEach((a) => add(a.split(":")[0].replaceAll("_", " "), "warn"));
  return out;
}

function ToolCard({ call }) {
  const [open, setOpen] = useState(false);
  const r = call.result;
  const status = r ? r.status || "ok" : "pending";
  const label = { pending_confirmation: "needs confirmation", undone: "undone", deferred: "deferred", saved: "saved", ok: "looked up", not_saved: "not saved", not_found: "not found", pending: "calling" }[status] || status;
  const Icon = status === "pending" ? LoaderCircle : status === "saved" || status === "ok" ? CircleCheck : CircleAlert;
  return html`
    <${motion.div} className="tool" layout initial=${{ opacity: 0, y: 8, scale: 0.98 }} animate=${{ opacity: 1, y: 0, scale: 1 }} exit=${{ opacity: 0 }}
      transition=${{ duration: 0.22 }} onClick=${() => setOpen(!open)} title="Click to see the full result">
      <div class="tool-top">
        <span class="tool-name">${TOOL_NAMES[call.name] || call.name}</span>
        <span class="tool-fn mono">${call.name}()</span>
        <span class=${`tool-status ${status}`}><${Icon} size=${13} className=${status === "pending" ? "spin" : ""} /> ${label}</span>
      </div>
      ${r && html`<div class="chips">${facts(r).map(([text, kind], i) => html`<span key=${i} class=${`chip ${kind || ""}`}>${text}</span>`)}</div>`}
      ${open && r && html`<pre class="json">${JSON.stringify(r, null, 2)}</pre>`}
    <//>
  `;
}

function RawLog({ logs, onClose }) {
  return html`
    <${motion.div} className="drawer-back" initial=${{ opacity: 0 }} animate=${{ opacity: 1 }} exit=${{ opacity: 0 }} onClick=${onClose} />
    <${motion.aside} className="drawer" initial=${{ x: "100%" }} animate=${{ x: 0 }} exit=${{ x: "100%" }} transition=${{ type: "tween", duration: 0.22 }}>
      <div class="panel-head"><${Terminal} size=${16} /> Raw log<span class="grow"></span>
        <button class="ghost" onClick=${onClose}><${X} size=${13} /> Close</button></div>
      <ul id="log">
        ${logs.length === 0 && html`<li class="startup">Nothing yet: start the mic.</li>`}
        ${logs.map((e, i) => html`<li key=${logs.length - i} class=${e.stage.replace(" ", "-")}>${`${e.at.toFixed(1)}s  [${e.stage}]  ${e.message}`}</li>`)}
      </ul>
    <//>
  `;
}

// ---------------------------------------------------------------- dashboard

// ledger_drafts: what each proposal was, and what happened to it
const KIND = { bill: "Sale", delivery: "Stock in", credit: "Udhaar given", repayment: "Udhaar paid back", expense: "Expense",
  correction: "Correction", price: "Price change", payment_correction: "Payment mode fix" };
const DRAFT = { pending: "Waiting for yes", parked: "Parked (ruko)", committed: "Saved", undone: "Undone", expired: "Expired",
  superseded: "Replaced", cancelled: "Cancelled", stale: "Records changed" };
const when = (iso) => new Date(iso).toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });

function Dashboard({ dbVersion }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [updated, setUpdated] = useState(null);
  const [error, setError] = useState("");
  const previous = useRef(null); // last data, to flash what changed

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const fresh = await (await fetch("/dashboard")).json();
      setData((old) => { previous.current = old; return fresh; });
      setUpdated(new Date());
      setError("");
    } catch (e) {
      setError("Couldn't load the records. Is the server running?");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [dbVersion]); // on opening the tab, and whenever kiro saves something
  useEffect(() => {                          // and every few seconds, for changes made anywhere else
    const timer = setInterval(() => document.visibilityState === "visible" && load(), 4000);
    return () => clearInterval(timer);
  }, []);

  if (!data) return html`<div class="dashboard"><p class="empty">${error || "Loading…"}</p></div>`;
  const t = data.today;
  const before = previous.current;
  const changedStock = (i) => before && before.items.find((b) => b.name === i.name)?.stock !== i.stock;
  const changedOwes = (a) => before && before.accounts.find((b) => b.name === a.name)?.owes !== a.owes;
  const maxOwes = Math.max(1, ...data.accounts.map((a) => a.owes));
  const items = [...data.items].sort((a, b) => (b.low - a.low) || a.name_en.localeCompare(b.name_en));
  const paidTotal = Math.max(1, t.cash + t.upi + t.udhaar);
  const row = { initial: { opacity: 0, backgroundColor: "rgba(57,197,207,0.35)" }, animate: { opacity: 1, backgroundColor: "rgba(57,197,207,0)" }, transition: { duration: 1.4 } };

  return html`
    <div class="dashboard">
      <div class="dash-bar">
        <span class="live"><i></i> Live</span>
        <span>Updates on its own whenever kiro saves something${updated ? ` · last updated ${updated.toLocaleTimeString()}` : ""}</span>
        <span class="grow" style=${{ flex: 1 }}></span>
        ${error && html`<span class="notice">${error}</span>`}
        <button class="ghost" onClick=${load}><${RefreshCw} size=${13} className=${loading ? "spin" : ""} /> Refresh</button>
      </div>

      <div class="kpis">
        <section class="panel kpi sales">
          <span class="kpi-label"><${IndianRupee} size=${15} /> Today's sales</span>
          <span class="kpi-value">${rupees(t.sales_total)}</span>
          <span class="kpi-sub">${t.sales_count} sale${t.sales_count === 1 ? "" : "s"} today</span>
        </section>
        <section class="panel kpi">
          <span class="kpi-label"><${Wallet} size=${15} /> How today's sales were paid</span>
          <div class="split">
            <b style=${{ width: `${(t.cash / paidTotal) * 100}%`, background: "var(--green)" }}></b>
            <b style=${{ width: `${(t.upi / paidTotal) * 100}%`, background: "var(--blue)" }}></b>
            <b style=${{ width: `${(t.udhaar / paidTotal) * 100}%`, background: "var(--orange)" }}></b>
          </div>
          <div class="legend">
            <div><i style=${{ background: "var(--green)" }}></i><span>Cash</span><span>${rupees(t.cash)}</span></div>
            <div><i style=${{ background: "var(--blue)" }}></i><span>UPI</span><span>${rupees(t.upi)}</span></div>
            <div><i style=${{ background: "var(--orange)" }}></i><span>Udhaar</span><span>${rupees(t.udhaar)}</span></div>
          </div>
        </section>
        <section class="panel kpi udhaar">
          <span class="kpi-label"><${Users} size=${15} /> Udhaar pending</span>
          <span class="kpi-value">${rupees(data.udhaar_pending)}</span>
          <span class="kpi-sub">${data.customers_owing} customer${data.customers_owing === 1 ? "" : "s"} owe money</span>
        </section>
        <section class="panel kpi expense">
          <span class="kpi-label"><${Receipt} size=${15} /> Expenses today</span>
          <span class="kpi-value">${rupees(data.expenses_today)}</span>
          <span class="kpi-sub">${data.expenses.length ? `latest: ${data.expenses[0].description}` : "None recorded"}</span>
        </section>
        <section class="panel kpi low">
          <span class="kpi-label"><${PackageX} size=${15} /> Low stock</span>
          <span class="kpi-value">${data.low_stock.length}</span>
          <span class="kpi-sub">${data.low_stock.length ? data.low_stock.join(", ") : "Everything is stocked"}</span>
        </section>
      </div>

      <div class="grid2">
        <${Waiting} drafts=${data.waiting} row=${row} />
        <${Memory} memory=${data.memory} />
      </div>

      <div class="grid2">
        <section class="panel">
          <div class="panel-head"><${Package} size=${16} /> Stock <span class="grow"></span><span class="kpi-sub">${data.items.length} items · low ones first</span></div>
          <div class="table-wrap">
            <table>
              <thead><tr><th>Item</th><th class="num">Price</th><th class="num">Stock</th><th>Level</th><th></th></tr></thead>
              <tbody>
                ${items.map((i) => html`
                  <tr key=${i.name} class=${i.low ? "low" : ""}>
                    <td>${i.name}<span class="en">${i.name_en}</span></td>
                    <td class="num">${rupees(i.price)}<span class="en">per ${i.unit}</span></td>
                    <td class=${`num ${changedStock(i) ? "flash" : ""}`} key=${`${i.name}-${i.stock}`}>${i.stock} ${i.unit}</td>
                    <td><div class="bar"><b style=${{ width: `${Math.max(0, Math.min(100, (i.stock / (i.low_stock_limit * 4)) * 100))}%`, background: i.low ? "var(--red)" : "var(--green)" }}></b></div></td>
                    <td>${i.low ? html`<span class="tag low">Low · order ${Math.max(0, i.low_stock_limit - i.stock)}</span>` : html`<span class="tag ok">OK</span>`}</td>
                  </tr>`)}
              </tbody>
            </table>
          </div>
        </section>

        <section class="panel">
          <div class="panel-head"><${IndianRupee} size=${16} /> Today's sales <span class="grow"></span><span class="kpi-sub">newest first</span></div>
          <div class="table-wrap">
            ${data.sales.length === 0 ? html`<p class="empty">No sales yet today.</p>` : html`
              <table>
                <thead><tr><th>Time</th><th>Item</th><th class="num">Qty</th><th class="num">Amount</th><th>Paid</th><th>Customer</th></tr></thead>
                <tbody>
                  <${AnimatePresence} initial=${false}>
                    ${data.sales.map((s) => html`
                      <${motion.tr} key=${s.id} ...${row}>
                        <td class="mono">${s.time}</td>
                        <td>${s.item}<span class="en">${s.item_en}</span></td>
                        <td class="num">${s.quantity} ${s.unit}</td>
                        <td class="num">${rupees(s.total)}</td>
                        <td>${s.udhaar_amount && s.udhaar_amount < s.total
                          ? html`<span class="tag udhaar">${rupees(s.udhaar_amount)} udhaar</span> <span class=${`tag ${s.payment_mode}`}>${PAY[s.payment_mode]}</span>`
                          : html`<span class=${`tag ${s.payment_mode}`}>${PAY[s.payment_mode]}</span>`}</td>
                        <td>${s.customer || html`<span class="empty">-</span>`}</td>
                      <//>`)}
                  <//>
                </tbody>
              </table>`}
          </div>
        </section>

        <section class="panel">
          <div class="panel-head"><${Users} size=${16} /> Who owes udhaar <span class="grow"></span><span class="kpi-sub">total ${rupees(data.udhaar_pending)}</span></div>
          <div class="table-wrap">
            ${data.accounts.length === 0 ? html`<p class="empty">Nobody owes anything.</p>` : html`
              <table>
                <thead><tr><th>Customer</th><th></th><th class="num">Owes</th></tr></thead>
                <tbody>
                  ${data.accounts.map((a) => html`
                    <tr key=${a.name}>
                      <td>${a.name}</td>
                      <td style=${{ width: "45%" }}><div class="bar"><b style=${{ width: `${(a.owes / maxOwes) * 100}%`, background: "var(--orange)" }}></b></div></td>
                      <td class=${`num ${changedOwes(a) ? "flash" : ""}`} key=${`${a.name}-${a.owes}`}>${rupees(a.owes)}</td>
                    </tr>`)}
                </tbody>
              </table>`}
          </div>
        </section>

        <section class="panel">
          <div class="panel-head"><${BookOpen} size=${16} /> Udhaar history <span class="grow"></span><span class="kpi-sub">latest first</span></div>
          <div class="table-wrap">
            <table>
              <thead><tr><th>When</th><th>Customer</th><th></th><th class="num">Amount</th><th class="num">Left after</th><th>From sale</th></tr></thead>
              <tbody>
                <${AnimatePresence} initial=${false}>
                  ${data.ledger.map((e) => html`
                    <${motion.tr} key=${e.id} ...${row}>
                      <td class="mono">${e.time}</td>
                      <td>${e.customer}</td>
                      <td><span class=${`tag ${e.kind}`}>${e.kind === "given" ? "Given" : "Paid back"}</span></td>
                      <td class="num">${rupees(e.amount)}</td>
                      <td class="num">${rupees(e.balance_after)}</td>
                      <td class="mono">${e.sale || html`<span class="empty">-</span>`}</td>
                    <//>`)}
                <//>
              </tbody>
            </table>
          </div>
        </section>
      </div>

      <div class="grid2">
        <section class="panel">
          <div class="panel-head"><${Receipt} size=${16} /> Expenses <span class="grow"></span><span class="kpi-sub">latest first</span></div>
          <div class="table-wrap short">
            ${data.expenses.length === 0 ? html`<p class="empty">No expenses recorded yet.</p>` : html`
              <table>
                <thead><tr><th>When</th><th>For</th><th class="num">Amount</th><th>Paid</th></tr></thead>
                <tbody>
                  <${AnimatePresence} initial=${false}>
                    ${data.expenses.map((e) => html`
                      <${motion.tr} key=${e.id} ...${row}>
                        <td class="mono">${e.time}</td>
                        <td>${e.description}</td>
                        <td class="num">${rupees(e.amount)}</td>
                        <td><span class=${`tag ${e.payment_mode}`}>${PAY[e.payment_mode] || e.payment_mode}</span></td>
                      <//>`)}
                  <//>
                </tbody>
              </table>`}
          </div>
        </section>

        <section class="panel">
          <div class="panel-head"><${Truck} size=${16} /> Stock deliveries and counts <span class="grow"></span><span class="kpi-sub">latest first</span></div>
          <div class="table-wrap short">
            ${stockLog(data).length === 0 ? html`<p class="empty">No deliveries recorded yet.</p>` : html`
              <table>
                <thead><tr><th>When</th><th>Item</th><th class="num">Change</th></tr></thead>
                <tbody>
                  <${AnimatePresence} initial=${false}>
                    ${stockLog(data).map((d) => html`
                      <${motion.tr} key=${d.id} ...${row}>
                        <td class="mono">${d.time}</td>
                        <td>${d.item}<span class="en">${d.item_en}</span></td>
                        <td class="num">${d.counted === undefined ? `+${d.quantity} ${d.unit}`
                          : `counted ${d.counted} ${d.unit} (books said ${d.recorded})`}</td>
                      <//>`)}
                  <//>
                </tbody>
              </table>`}
          </div>
        </section>
      </div>

      <section class="panel">
        <div class="panel-head"><${ScrollText} size=${16} /> Transaction journal <span class="grow"></span>
          <span class="kpi-sub">every money or stock request kiro handled, and what happened to it · latest first</span></div>
        <div class="table-wrap">
          ${data.journal.length === 0 ? html`<p class="empty">Nothing yet.</p>` : html`
            <table>
              <thead><tr><th>When</th><th>Kind</th><th>Kiro's read-back</th><th>Outcome</th><th>How</th><th>ID</th></tr></thead>
              <tbody>
                <${AnimatePresence} initial=${false}>
                  ${data.journal.map((d) => html`
                    <${motion.tr} key=${`${d.id}-${d.status}`} ...${row} class=${["committed", "undone"].includes(d.status) ? "" : "dim"}>
                      <td class="mono">${d.time}</td>
                      <td>${KIND[d.kind] || d.kind}</td>
                      <td>${d.readback}</td>
                      <td><span class=${`tag draft-${d.status}`}>${DRAFT[d.status] || d.status}</span></td>
                      <td class="kpi-sub">${d.status === "committed" || d.status === "undone"
                        ? (d.auto ? "saved straight away" : `after the owner's yes, ${d.committed}`) : html`<span class="empty">-</span>`}</td>
                      <td class="mono kpi-sub">${d.id}</td>
                    <//>`)}
                <//>
              </tbody>
            </table>`}
        </div>
      </section>
    </div>
  `;
}

function Waiting({ drafts, row }) {
  return html`
    <section class=${`panel ${drafts.length ? "attention" : ""}`}>
      <div class="panel-head"><${ClipboardCheck} size=${16} /> Waiting for the owner's yes <span class="grow"></span>
        <span class="kpi-sub">read back, not saved yet</span></div>
      ${drafts.length === 0 ? html`<p class="empty">Nothing waiting. Entries that need a check (big amounts, new customers, split payments) show up here until the owner says yes.</p>` : html`
        <div class="cards">
          <${AnimatePresence} initial=${false}>
            ${drafts.map((d) => html`
              <${motion.div} key=${d.id} class="card" ...${row}>
                <div class="card-top">
                  <span class="tag draft-pending">${KIND[d.kind] || d.kind}</span>
                  <span class=${`tag draft-${d.status}`}>${DRAFT[d.status]}</span>
                  <span class="grow"></span>
                  <span class="kpi-sub">${d.expired ? "expired: dropped on the next turn" : `expires ${d.expires}`}</span>
                </div>
                <div class="card-text">${d.readback}</div>
                <div class="kpi-sub mono">${d.time} · ${d.id}</div>
              <//>`)}
          <//>
        </div>`}
    </section>`;
}

function Memory({ memory }) {
  const open = memory.open_loops.filter((l) => l.status === "open");
  const resolved = memory.open_loops.filter((l) => l.status !== "open");
  return html`
    <section class="panel">
      <div class="panel-head"><${Brain} size=${16} /> Kiro's memory <span class="grow"></span>
        <span class="tag language"><${Languages} size=${12} /> Replies in ${memory.reply_language}</span></div>
      ${memory.error && html`<p class="notice">${memory.error}</p>`}
      <div class="memory">
        <div>
          <div class="memory-head">Shop facts <span class="kpi-sub">${memory.facts.length}</span></div>
          ${memory.facts.length === 0 ? html`<p class="empty">Nothing yet. Try “याद रखना, रविवार को दुकान बंद रहती है”.</p>` :
            memory.facts.map((f) => html`
              <div class="note" key=${f.id}>
                <b>${f.subject}</b><span>${f.text}</span>
                <span class="kpi-sub">${when(f.updated_at || f.created_at)}${f.updated_at ? " · updated" : ""}</span>
              </div>`)}
        </div>
        <div>
          <div class="memory-head">Open loops <span class="kpi-sub">${open.length} open${resolved.length ? `, ${resolved.length} done` : ""}</span></div>
          ${memory.open_loops.length === 0 ? html`<p class="empty">No follow-ups. Try “परसों MCD वाले आएंगे”.</p>` :
            [...open, ...resolved].map((l) => html`
              <div class=${`note ${l.status === "open" ? "" : "resolved"}`} key=${l.id}>
                <b>${l.subject}</b><span>${l.text}</span>
                ${l.resolution && html`<span class="resolution"><${CircleCheck} size=${12} /> ${l.resolution}</span>`}
                <span class="kpi-sub">${when(l.created_at)}${l.status === "open" ? "" : " · done"}</span>
              </div>`)}
        </div>
      </div>
    </section>`;
}

createRoot(document.getElementById("root")).render(html`<${App} />`);
