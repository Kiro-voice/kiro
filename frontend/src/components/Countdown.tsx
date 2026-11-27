import { useEffect, useRef, useState } from "react";

/**
 * Countdown that pauses while `paused` is true (e.g. the shopkeeper is speaking) and calls
 * `onExpire` once. Restarts whenever `resetKey` changes.
 */
export function useCountdown(totalMs: number, paused: boolean, resetKey: string, onExpire: () => void): number {
  const [left, setLeft] = useState(totalMs);
  const leftRef = useRef(totalMs);
  const firedRef = useRef(false);
  const expireRef = useRef(onExpire);
  expireRef.current = onExpire;
  const pausedRef = useRef(paused);
  pausedRef.current = paused;

  useEffect(() => {
    leftRef.current = totalMs;
    firedRef.current = false;
    setLeft(totalMs);
    if (totalMs <= 0) return;
    let last = performance.now();
    const id = window.setInterval(() => {
      const now = performance.now();
      const dt = now - last;
      last = now;
      if (pausedRef.current || firedRef.current) return;
      leftRef.current = Math.max(0, leftRef.current - dt);
      setLeft(leftRef.current);
      if (leftRef.current <= 0 && !firedRef.current) {
        firedRef.current = true;
        expireRef.current();
      }
    }, 100);
    return () => window.clearInterval(id);
  }, [totalMs, resetKey]);

  return left;
}

export function Ring({ left, total, color = "var(--brand)" }: { left: number; total: number; color?: string }) {
  const r = 23;
  const c = 2 * Math.PI * r;
  const frac = total > 0 ? left / total : 0;
  return (
    <div className="ring" aria-label={`${Math.ceil(left / 1000)} second`}>
      <svg width="54" height="54" viewBox="0 0 54 54">
        <circle cx="27" cy="27" r={r} stroke="var(--surface-2)" strokeWidth="6" fill="none" />
        <circle
          cx="27"
          cy="27"
          r={r}
          stroke={color}
          strokeWidth="6"
          fill="none"
          strokeLinecap="round"
          strokeDasharray={c}
          strokeDashoffset={c * (1 - frac)}
          style={{ transition: "stroke-dashoffset 100ms linear" }}
        />
      </svg>
      <span>{Math.ceil(left / 1000)}</span>
    </div>
  );
}
