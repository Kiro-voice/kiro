// The kiro test page, in React (loaded from a CDN, no build step; htm lets us write HTML-like markup in plain JS).
import React, { useEffect, useRef, useState } from "https://esm.sh/react@18.3.1";
import { createRoot } from "https://esm.sh/react-dom@18.3.1/client?deps=react@18.3.1";
import htm from "https://esm.sh/htm@3.1.1";
import { Activity as ActivityIcon, Keyboard, MessageSquare, Mic, MicOff, Terminal } from "https://esm.sh/lucide-react@0.468.0?deps=react@18.3.1";
import { VoiceConnection, chime } from "./voice.js";

const html = htm.bind(React.createElement);

function App() {
  const [settings, setSettings] = useState(null);
  const [running, setRunning] = useState(false);
  const [level, setLevel] = useState(0);
  const [speaking, setSpeaking] = useState(false);
  const [holding, setHolding] = useState(false);       // Space held: talking without the wake word
  const [thinking, setThinking] = useState(false);     // a turn went to the agent, no reply yet
  const [awake, setAwake] = useState(false);           // listening window open (wake word heard)
  const [secondsLeft, setSecondsLeft] = useState(null); // window countdown; null when the window has no time limit
  const [chat, setChat] = useState([]);                // {who: "you" | "kiro", text, instant, open}
  const [hearing, setHearing] = useState([]);          // transcripts of the turn still being spoken
  const [tools, setTools] = useState([]);              // tool calls, newest first
  const [logs, setLogs] = useState([]);                // debug log, newest first

  const [notice, setNotice] = useState("");             // short hint, e.g. Space pressed with the mic off

  const connection = useRef(null);
  const runningNow = useRef(false);
  const speakingNow = useRef(false);
  const lastAt = useRef(0); // stream time of the latest server event, for browser log lines

  useEffect(() => {
    fetch("/settings").then((r) => r.json()).then(setSettings);
  }, []);

  // Listening window countdown. Paused while kiro speaks: the server's window clock also stops then.
  useEffect(() => {
    if (secondsLeft === null) return;
    const timer = setInterval(() => {
      if (!speakingNow.current) setSecondsLeft((s) => (s > 0 ? s - 1 : s));
    }, 1000);
    return () => clearInterval(timer);
  }, [secondsLeft === null]);

  // Hold Space to talk without saying "Kiro"; letting go sends the turn.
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
      e.preventDefault();
      if (e.repeat || held) return;
      if (!runningNow.current) {
        setNotice("Turn the mic on first: click the mic button");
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
      e.preventDefault();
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

  const addLog = (entry) => setLogs((l) => [entry, ...l]);

  function handle(event) {
    if (event.at !== undefined) lastAt.current = event.at;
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
      case "tool":
        setTools((t) => [event, ...t]);
        break;
      case "wake":
        chime();
        setAwake(true);
        setSecondsLeft(event.seconds); // null: open until Stop, no countdown
        break;
      case "log":
        addLog(event);
        if (event.stage === "window" && event.message.startsWith("closed")) { setAwake(false); setSecondsLeft(null); }
        break;
    }
  }

  async function start() {
    setChat([]); setHearing([]); setTools([]); setLogs([]); setAwake(false); setSecondsLeft(null); setThinking(false);
    connection.current = new VoiceConnection({
      onEvent: handle,
      onLevel: setLevel,
      onSpeaking: (s) => { speakingNow.current = s; setSpeaking(s); },
      onBrowserLog: (message) => addLog({ at: lastAt.current, stage: "browser", message }),
      onClose: stop,
    });
    await connection.current.start(settings.noise_suppression);
    runningNow.current = true;
    setRunning(true);
  }

  function stop() {
    connection.current?.stop();
    connection.current = null;
    runningNow.current = false;
    speakingNow.current = false;
    setRunning(false); setSpeaking(false); setHolding(false); setThinking(false); setAwake(false); setSecondsLeft(null); setLevel(0);
  }

  const status = !running ? ["Mic off", "off"]
    : speaking ? ["Kiro is speaking", "speaking"]
    : holding ? ["Talking… let go of Space to send", "holding"]
    : thinking ? ["Kiro is thinking…", "thinking"]
    : awake ? [secondsLeft !== null ? `Listening, ${secondsLeft}s left` : "Listening, just talk", "awake"]
    : ["Say “Kiro” or hold Space", "idle"];

  return html`
    <header>
      <div class="brand">
        <h1>kiro</h1>
        <span>voice bookkeeping · test console</span>
      </div>
      ${settings && html`<${SettingChips} settings=${settings} />`}
    </header>

    <section class="controls">
      <button
        class=${`mic ${running ? "on" : ""} ${holding ? "holding" : ""} ${speaking ? "speaking" : ""}`}
        style=${running && !speaking ? { boxShadow: `0 0 0 ${6 + level * 30}px var(--ring)` } : {}}
        disabled=${!settings}
        onClick=${(e) => { e.currentTarget.blur(); running ? stop() : start(); }}
        title=${running ? "Stop listening" : "Start listening"}
      >
        <${running ? Mic : MicOff} size=${40} strokeWidth=${1.8} />
      </button>
      <div class="control-text">
        <span class=${`status ${status[1]}`}>${status[0]}</span>
        ${notice && html`<span class="notice">${notice}</span>`}
        <span class="hint">
          ${running ? "Click the mic to stop" : "Click the mic to start"}
          <span class="sep">·</span>
          <${Keyboard} size=${14} /> Hold <kbd>Space</kbd> to talk without saying “Kiro”
        </span>
      </div>
    </section>

    <main>
      <${Conversation} chat=${chat} hearing=${hearing} thinking=${thinking} />
      <${Activity} tools=${tools} />
    </main>

    <${DebugLog} logs=${logs} />
  `;
}

function SettingChips({ settings }) {
  const chips = [
    ["Speech to text", settings.stt_provider],
    ["Wake word", settings.wake_word_mode],
    ["Turn model", settings.turn_model],
    ["Agent", settings.agent_model],
    ["Noise suppression", settings.noise_suppression],
    ["Instant replies", settings.instant_replies_on ? "on" : "off"],
    ["Interrupting kiro", settings.interrupting_on ? "on" : "off (mic paused while kiro speaks; planned: say “Kiro”)"],
  ];
  return html`
    <div class="chips">
      ${chips.map(([name, value]) => html`
        <span key=${name} class=${`chip ${value.startsWith("off") ? "off" : ""}`}>${name}: <b>${value}</b></span>`)}
    </div>
  `;
}

function Conversation({ chat, hearing, thinking }) {
  const bottom = useRef(null);
  useEffect(() => { bottom.current?.scrollIntoView({ block: "nearest" }); }, [chat, hearing, thinking]);
  return html`
    <section class="panel">
      <h2><${MessageSquare} size=${16} /> Conversation</h2>
      <div class="chat">
        ${chat.length === 0 && hearing.length === 0 && html`<p class="empty">Click the mic, then say “Kiro” and talk, or hold Space.</p>`}
        ${chat.map((m, i) => html`
          <div key=${i} class=${`bubble ${m.who} ${m.instant ? "instant" : ""}`}>
            <span class="who">${m.who === "you" ? "You" : m.instant ? "Kiro (instant)" : "Kiro"}</span>
            ${m.text}
          </div>`)}
        ${hearing.length > 0 && html`
          <div class="bubble you hearing"><span class="who">You (still talking…)</span>${hearing.join(" ")}</div>`}
        ${thinking && html`<div class="bubble kiro thinking"><span class="who">Kiro</span><span class="dots"><i></i><i></i><i></i></span></div>`}
        <div ref=${bottom}></div>
      </div>
    </section>
  `;
}

// Tool calls for now; this is where database updates will show once the tools save records.
function Activity({ tools }) {
  return html`
    <section class="panel">
      <h2><${ActivityIcon} size=${16} /> Activity</h2>
      ${tools.length === 0 && html`<p class="empty">Tool calls show here. Records will show here once the database is connected.</p>`}
      <ul class="tools">
        ${tools.map((t, i) => html`
          <li key=${tools.length - i}>
            <div class="tool-head"><b>${t.name}</b><span class="at">${t.at.toFixed(1)}s</span></div>
            <div class="tool-result">${t.result}</div>
          </li>`)}
      </ul>
    </section>
  `;
}

function DebugLog({ logs }) {
  return html`
    <section class="panel">
      <h2><${Terminal} size=${16} /> Debug log</h2>
      <ul id="log">
        ${logs.map((e, i) => html`
          <li key=${logs.length - i} class=${e.stage.replace(" ", "-")}>${`${e.at.toFixed(1)}s  [${e.stage}]  ${e.message}`}</li>`)}
      </ul>
    </section>
  `;
}

createRoot(document.getElementById("root")).render(html`<${App} />`);
