import { api } from "../api";
import { FLAG_LABEL, PAY_LABEL, qty, rupees } from "../format";
import { useStore } from "../store";
import type { Card } from "../types";
import { voice } from "../voice/controller";
import { Ring, useCountdown } from "./Countdown";

function CardBody({ card }: { card: Card }) {
  return (
    <>
      <ul className="card-lines">
        {card.lines.map((l, i) => (
          <li key={`${l.product_id ?? l.name}-${i}`}>
            <span>
              {qty(l.qty, l.unit)} · <b>{l.name}</b>
              {l.is_new && <span className="new">naya</span>}
            </span>
            <span>
              {l.unit_price !== null && (
                <span style={{ color: "var(--muted)", fontSize: 16 }}>@{rupees(l.unit_price)} </span>
              )}
              {l.total !== null && <b>{rupees(l.total)}</b>}
            </span>
          </li>
        ))}
      </ul>
      <div className="card-meta">
        {card.customer && <span>👤 {card.customer.name}</span>}
        {card.payment_mode && <span>{PAY_LABEL[card.payment_mode] ?? card.payment_mode}</span>}
      </div>
      {card.risk_flags.length > 0 && (
        <div className="flags">
          {card.risk_flags.map((f) => (
            <span className="flag" key={f}>
              ⚠️ {FLAG_LABEL[f] ?? f}
            </span>
          ))}
        </div>
      )}
    </>
  );
}

/**
 * Read-back for one sentence: all cards of a group are confirmed together.
 * 4 s countdown (paused while the shopkeeper speaks); silence ⇒ save.
 * requires_explicit ⇒ big digits, no countdown, needs "Haan".
 */
export function CardGroup({ cards }: { cards: Card[] }) {
  const speaking = useStore((s) => s.userSpeaking || s.micState === "processing");
  const lead = cards[0];
  const explicit = cards.some((c) => c.requires_explicit);
  const countdown = explicit ? 0 : Math.max(...cards.map((c) => c.countdown_ms));
  const key = cards.map((c) => c.id).join(",");
  const left = useCountdown(countdown, speaking, key, () => {
    void voice.action(() => api.cardTimeout(lead.id));
  });
  const total = cards.reduce((n, c) => n + (c.total ?? 0), 0);
  const anyTotal = cards.some((c) => c.total !== null);

  return (
    <div className={`card${explicit ? " explicit" : ""}`} role="dialog" aria-label="Sahi hai?">
      <div className="card-head">
        <h3>{cards.length === 1 ? lead.title : `${cards.length} entries`}</h3>
        {countdown > 0 && <Ring left={left} total={countdown} />}
      </div>
      {cards.map((c, i) => (
        <div key={c.id} style={i > 0 ? { borderTop: "1px solid var(--line)", marginTop: 8, paddingTop: 8 } : undefined}>
          {cards.length > 1 && <div style={{ fontWeight: 700 }}>{c.title}</div>}
          <CardBody card={c} />
          {c.requires_explicit && c.big_digits && <div className="big-digits">{c.big_digits}</div>}
        </div>
      ))}
      {anyTotal && <div className="card-total">{rupees(total)}</div>}
      <div className="yesno">
        <button className="btn-yes" onClick={() => void voice.action(() => api.cardConfirm(lead.id))}>
          ✓ Haan
        </button>
        <button className="btn-no" onClick={() => void voice.action(() => api.cardCancel(lead.id))}>
          ✕ Nahi
        </button>
      </div>
      {explicit && (
        <div style={{ textAlign: "center", color: "var(--muted)", marginTop: 8, fontSize: 15 }}>
          Number pakka karo — “haan” bolo ya dabao
        </div>
      )}
    </div>
  );
}

/** Groups pending cards by group_id (cards from one sentence confirm together). */
export function PendingCards({ cards }: { cards: Card[] }) {
  const groups = new Map<string, Card[]>();
  for (const c of cards) {
    const k = c.group_id ?? c.id;
    groups.set(k, [...(groups.get(k) ?? []), c]);
  }
  return (
    <>
      {[...groups.entries()].map(([k, g]) => (
        <CardGroup key={k} cards={g} />
      ))}
    </>
  );
}

export { CardBody };
