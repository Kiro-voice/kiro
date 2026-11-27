import { useEffect, useState } from "react";
import { api, ApiError, onAuthError } from "./api";
import { KeypadSheet } from "./components/Keypad";
import { MicButton } from "./components/MicButton";
import { SettingsSheet } from "./components/Settings";
import { todayKey } from "./format";
import { Home } from "./screens/Home";
import { BikriScreen, KhataScreen, RestockScreen, StockScreen } from "./screens/Lists";
import { applySnapshot, setState, useStore } from "./store";
import type { Snapshot, Summary } from "./types";
import { voice } from "./voice/controller";

type Tab = "home" | "stock" | "bikri" | "khata" | "restock";

const TABS: { id: Tab; icon: string; label: string }[] = [
  { id: "home", icon: "🏠", label: "Home" },
  { id: "stock", icon: "📦", label: "Stock" },
  { id: "bikri", icon: "🛒", label: "Bikri" },
  { id: "khata", icon: "📒", label: "Khata" },
  { id: "restock", icon: "🚚", label: "Restock" },
];

const SUMMARY_KEY = "kiro.summary.date";

function summaryDue(): boolean {
  try {
    return localStorage.getItem(SUMMARY_KEY) !== todayKey();
  } catch {
    return true;
  }
}

function markSummary(): void {
  try {
    localStorage.setItem(SUMMARY_KEY, todayKey());
  } catch {
    /* ignore */
  }
}

function SummarySheet({ summary, onClose }: { summary: Summary; onClose: () => void }) {
  return (
    <div className="scrim" onClick={onClose}>
      <div className="sheet" onClick={(e) => e.stopPropagation()} role="dialog" aria-label="Subah ki report">
        <div className="sheet-head">
          <h2>☀️ Aaj ki shuruaat</h2>
          <button className="icon-btn" onClick={onClose} aria-label="Band karo">
            ✕
          </button>
        </div>
        <ul className="summary-lines">
          {summary.lines.map((l, i) => (
            <li key={i}>{l}</li>
          ))}
        </ul>
        <button className="secondary" onClick={() => voice.speak(summary.speak)}>
          🔊 Phir se suno
        </button>
        <button className="primary" onClick={onClose}>
          Theek hai
        </button>
      </div>
    </div>
  );
}

function StartScreen({ onStart, error }: { onStart: () => void; error: string | null }) {
  return (
    <div className="start">
      <div style={{ fontSize: 72 }}>🎙️</div>
      <h1>Kiro</h1>
      <p>Bolo, Kiro likhega. Stock, bikri, udhaar — sab awaaz se.</p>
      {error && <p style={{ color: "var(--danger)" }}>{error}</p>}
      <button className="primary" onClick={onStart}>
        ▶ Kiro shuru karo
      </button>
      <p style={{ fontSize: 14 }}>Mic ki permission maangega</p>
    </div>
  );
}

function TokenScreen() {
  const [open, setOpen] = useState(false);
  return (
    <div className="start">
      <div style={{ fontSize: 64 }}>🔑</div>
      <h1>Token chahiye</h1>
      <p>Server ne token nahi maana. Settings mein shop token daalo.</p>
      <button className="primary" onClick={() => setOpen(true)}>
        Token daalo
      </button>
      {open && <SettingsSheet onClose={() => setOpen(false)} />}
    </div>
  );
}

export function App() {
  const [tab, setTab] = useState<Tab>("home");
  const [booted, setBooted] = useState(false);
  const [started, setStarted] = useState(false);
  const [bootError, setBootError] = useState<string | null>(null);
  const [settings, setSettings] = useState(false);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [pendingSummary, setPendingSummary] = useState<Summary | null>(null);
  const shopName = useStore((s) => s.snap?.shop.name ?? "Kiro");
  const unauthorized = useStore((s) => s.unauthorized);
  const keypadOpen = useStore((s) => s.keypadOpen);
  const offlinePending = useStore((s) => s.offlinePending);
  const online = useStore((s) => s.online);
  const toasts = useStore((s) => s.toasts);
  const lowCount = useStore((s) => s.snap?.tiles.low_stock_count ?? 0);
  const trayCount = useStore((s) => s.snap?.check_tray.length ?? 0);
  const mode = useStore((s) => s.snap?.mode);

  // Boot: config + state.
  useEffect(() => {
    const off = onAuthError(() => setState({ unauthorized: true }));
    (async () => {
      try {
        const [cfg, snap] = await Promise.all([api.config(), api.state()]);
        voice.setConfig(cfg);
        setState({ config: cfg });
        applySnapshot(snap);
        setBooted(true);
        if (summaryDue()) {
          api.summary().then(setPendingSummary).catch(() => undefined);
        }
        void voice.drainOffline();
      } catch (err) {
        if (err instanceof ApiError && (err.status === 401 || err.status === 403)) setState({ unauthorized: true });
        else setBootError("Server se connect nahi hua. Backend chal raha hai?");
        setBooted(true);
      }
    })();
    return () => {
      off();
    };
  }, []);

  // Live updates (Restock tab etc.) via SSE.
  useEffect(() => {
    if (!booted || unauthorized || bootError) return;
    const es = new EventSource(api.eventsUrl());
    es.addEventListener("state", (e) => {
      try {
        applySnapshot(JSON.parse((e as MessageEvent<string>).data) as Snapshot);
      } catch {
        /* malformed event */
      }
    });
    es.onopen = () => setState({ online: true });
    return () => es.close();
  }, [booted, unauthorized, bootError]);

  // Mode changes flip the listening policy.
  useEffect(() => {
    voice.applyListeningPolicy();
  }, [mode]);

  const start = async () => {
    setStarted(true);
    try {
      await voice.start();
    } catch {
      /* toast already shown; app still usable by typing / keypad */
    }
    if (pendingSummary) {
      setSummary(pendingSummary);
      voice.speak(pendingSummary.speak);
      markSummary();
      setPendingSummary(null);
    }
  };

  if (unauthorized) return <TokenScreen />;
  if (!booted) return <div className="start">Load ho raha hai…</div>;
  if (bootError)
    return (
      <StartScreen
        error={bootError}
        onStart={() => {
          window.location.reload();
        }}
      />
    );
  if (!started) return <StartScreen error={null} onStart={() => void start()} />;

  return (
    <div className="app">
      <header className="topbar">
        <h1>🏪 {shopName}</h1>
        {!online && <span className="pill danger">offline</span>}
        {offlinePending > 0 && <span className="pill warn">{offlinePending} pending</span>}
        <button className="icon-btn" onClick={() => setSettings(true)} aria-label="Settings">
          ⚙️
        </button>
      </header>

      <main className="content">
        {tab === "home" && <Home />}
        {tab === "stock" && <StockScreen />}
        {tab === "bikri" && <BikriScreen />}
        {tab === "khata" && <KhataScreen />}
        {tab === "restock" && <RestockScreen />}
      </main>

      <MicButton />

      <nav className="nav">
        <div className="nav-inner">
          {TABS.map((t) => (
            <button key={t.id} className={tab === t.id ? "on" : ""} onClick={() => setTab(t.id)} aria-current={tab === t.id}>
              <span className="ni">{t.icon}</span>
              <span>
                {t.label}
                {t.id === "restock" && lowCount > 0 && <span className="badge">{lowCount}</span>}
                {t.id === "home" && trayCount > 0 && <span className="badge">{trayCount}</span>}
              </span>
            </button>
          ))}
        </div>
      </nav>

      <div className="toasts" aria-live="assertive">
        {toasts.map((t) => (
          <div key={t.id} className={`toast ${t.tone}`}>
            {t.text}
          </div>
        ))}
      </div>

      {settings && <SettingsSheet onClose={() => setSettings(false)} />}
      {keypadOpen && <KeypadSheet />}
      {summary && <SummarySheet summary={summary} onClose={() => setSummary(null)} />}
    </div>
  );
}
