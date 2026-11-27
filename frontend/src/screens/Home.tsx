import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { PendingCards } from "../components/CardView";
import { ActivityFeed, CheckTray } from "../components/Feed";
import { QuestionView } from "../components/QuestionView";
import { rupees } from "../format";
import { applySnapshot, toast, useStore } from "../store";
import type { Mode } from "../types";
import { voice } from "../voice/controller";

function ModeToggle({ mode }: { mode: Mode }) {
  const set = async (m: Mode) => {
    if (m === mode) return;
    try {
      applySnapshot(await api.setMode(m));
      voice.applyListeningPolicy();
    } catch {
      toast("Mode nahi badla", "error");
    }
  };
  return (
    <div className="mode-toggle" role="tablist">
      <button className={mode === "command" ? "on" : ""} onClick={() => void set("command")} role="tab" aria-selected={mode === "command"}>
        🎙️ Command
      </button>
      <button className={mode === "counter" ? "on" : ""} onClick={() => void set("counter")} role="tab" aria-selected={mode === "counter"}>
        🧾 Counter
      </button>
    </div>
  );
}

function Transcript() {
  const transcript = useStore((s) => s.transcript);
  const reply = useStore((s) => s.lastReply);
  const micState = useStore((s) => s.micState);
  const level = useStore((s) => s.level);
  const status =
    micState === "capturing"
      ? "🔴 Sun raha hoon…"
      : micState === "processing"
        ? "⏳ Samajh raha hoon…"
        : micState === "speaking"
          ? "🔊 Kiro bol raha hai"
          : micState === "listening"
            ? "👂 Sun raha hoon"
            : micState === "off"
              ? "🔇 Mic band"
              : "Mic dabao";
  return (
    <div className="transcript" aria-live="polite">
      <div className="status">{status}</div>
      {transcript && <div className="heard">“{transcript}”</div>}
      {reply && <div className="reply">🤖 {reply}</div>}
      <div className="meter">
        <div style={{ width: `${Math.round(level * 100)}%` }} />
      </div>
    </div>
  );
}

function TypeBox() {
  const [text, setText] = useState("");
  return (
    <form
      className="type-row"
      onSubmit={(e) => {
        e.preventDefault();
        const t = text.trim();
        if (!t) return;
        setText("");
        void voice.sendText(t, "typed");
      }}
    >
      <input value={text} onChange={(e) => setText(e.target.value)} placeholder="⌨️ Type karo… (jaise: 20 Parle-G aaye)" aria-label="Type karo" />
      <button type="submit">Bhejo</button>
    </form>
  );
}

export function Home() {
  const snap = useStore((s) => s.snap);
  const cards = useStore((s) => s.cards);
  const question = useStore((s) => s.question);
  if (!snap) return <div className="empty">Load ho raha hai…</div>;
  const t = snap.tiles;
  return (
    <>
      <ModeToggle mode={snap.mode} />
      {snap.mode === "counter" &&
        (snap.counter_paused ? (
          <div className="banner paused">⏸️ Kiro sun nahi raha · “Kiro, suno” bolo</div>
        ) : (
          <div className="banner listen">
            <span className="dot" /> Kiro sun raha hai
          </div>
        ))}
      <div className="tiles">
        <div className="tile">
          <div className="ico">🛒</div>
          <div className="val">{rupees(t.sales_today)}</div>
          <div className="lbl">Aaj ki bikri</div>
        </div>
        <div className="tile">
          <div className="ico">📒</div>
          <div className="val">{rupees(t.udhaar_total)}</div>
          <div className="lbl">Udhaar</div>
        </div>
        <div className={`tile${t.low_stock_count > 0 ? " alert" : ""}`}>
          <div className="ico">📉</div>
          <div className="val">{t.low_stock_count}</div>
          <div className="lbl">Kam stock</div>
        </div>
      </div>
      <Transcript />
      <PendingFocus focusKey={question?.id ?? cards[0]?.id ?? null}>
        {question && <QuestionView q={question} />}
        {cards.length > 0 && <PendingCards cards={cards} />}
      </PendingFocus>
      <CheckTray items={snap.check_tray} />
      <TypeBox />
      <ActivityFeed entries={snap.activity} />
    </>
  );
}

/** Keeps a new read-back card or question fully visible above the mic dock. */
function PendingFocus({ focusKey, children }: { focusKey: string | null; children: React.ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (focusKey && ref.current) ref.current.scrollIntoView({ behavior: "smooth", block: "center" });
  }, [focusKey]);
  return <div ref={ref} className="pending-focus">{children}</div>;
}
