import { api } from "../api";
import { useStore } from "../store";
import type { Question } from "../types";
import { voice } from "../voice/controller";
import { Ring, useCountdown } from "./Countdown";

export function QuestionView({ q }: { q: Question }) {
  const speaking = useStore((s) => s.userSpeaking || s.micState === "processing" || s.micState === "speaking");
  const total = q.timeout_ms || 8000;
  const left = useCountdown(total, speaking, q.id, () => {
    void voice.action(() => api.questionTimeout());
  });
  return (
    <div className="question" role="dialog" aria-label={q.prompt}>
      <div className="prompt">
        <span style={{ flex: 1 }}>❓ {q.prompt}</span>
        <Ring left={left} total={total} color="var(--accent)" />
      </div>
      {q.options.length > 0 && (
        <div className="options">
          {q.options.map((o) => (
            <button key={o.id} onClick={() => void voice.action(() => api.questionAnswer(o.id))}>
              {o.label}
            </button>
          ))}
        </div>
      )}
      <div style={{ color: "var(--muted)", fontSize: 15, marginTop: 8 }}>Bol ke jawab do, ya upar dabao</div>
    </div>
  );
}
