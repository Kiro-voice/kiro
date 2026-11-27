import { useStore } from "../store";
import { voice } from "../voice/controller";

const HINT: Record<string, string> = {
  off: "Dabao aur bolo",
  idle: "Dabao aur bolo · daba ke rakho = hold",
  listening: "“Kiro …” bolo",
  capturing: "Sun raha hoon…",
  processing: "Samajh raha hoon…",
  speaking: "Kiro bol raha hai",
};

export function MicButton() {
  const micState = useStore((s) => s.micState);
  const hold = useStore((s) => s.holdActive);
  const tap = useStore((s) => s.tapActive);
  const holdHint = useStore((s) => s.holdHint);
  const mode = useStore((s) => s.snap?.mode ?? "command");

  let hint = HINT[micState];
  if (hold) hint = "Chhodo to bhej dunga";
  else if (tap && micState === "listening") hint = "Boliye…";
  else if (mode === "counter" && micState === "listening") hint = "Counter sun raha hai";

  return (
    <div className="mic-wrap">
      {holdHint && <div className="mic-hint warn">Shor zyada hai — button daba ke boliye</div>}
      <div className="mic-hint">{hint}</div>
      <button
        className={`mic ${hold ? "capturing" : micState}`}
        aria-label="Mic"
        onPointerDown={(e) => {
          e.preventDefault();
          (e.currentTarget as HTMLButtonElement).setPointerCapture(e.pointerId);
          voice.pressStart();
        }}
        onPointerUp={() => voice.pressEnd()}
        onPointerCancel={() => voice.pressCancel()}
        onContextMenu={(e) => e.preventDefault()}
      >
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round">
          <rect x="9" y="3" width="6" height="11" rx="3" fill="currentColor" />
          <path d="M5 11a7 7 0 0 0 14 0" />
          <path d="M12 18v3" />
        </svg>
      </button>
    </div>
  );
}
