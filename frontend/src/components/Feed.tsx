import { api } from "../api";
import { PAY_LABEL, rupees } from "../format";
import type { CheckItem, Entry } from "../types";
import { voice } from "../voice/controller";
import { CardBody } from "./CardView";

const TYPE_ICON: Record<Entry["type"], string> = {
  opening: "📦",
  stock_in: "📦",
  sale: "🛒",
  payment: "💰",
  void: "↩️",
};

export function EntryRow({ e, undo = true }: { e: Entry; undo?: boolean }) {
  const struck = e.status === "superseded" || e.status === "voided";
  return (
    <div className={`row${struck ? " struck" : ""}`}>
      <span style={{ fontSize: 24 }} aria-hidden>
        {TYPE_ICON[e.type]}
      </span>
      <div className="grow">
        <div className="title">{e.label}</div>
        <div className="sub">
          {e.time_label}
          {e.payment_mode && <> · {PAY_LABEL[e.payment_mode]}</>}
          {e.customer && <> · {e.customer.name}</>}
          {e.status === "pending" && <span className="tag">pending</span>}
          {e.status === "superseded" && <span className="tag">badla</span>}
          {e.status === "voided" && <span className="tag">hataya</span>}
          {e.amends_entry_id && e.status === "active" && <span className="tag">sudhara</span>}
          {e.source === "counter" && <span className="tag">counter</span>}
        </div>
      </div>
      {e.type !== "void" && <div className="amt">{rupees(e.total)}</div>}
      {undo && e.status === "active" && e.type !== "void" && e.type !== "opening" && (
        <button className="row-btn" onClick={() => void voice.action(() => api.undo(e.id))} aria-label="Undo">
          ↩︎ Undo
        </button>
      )}
    </div>
  );
}

export function ActivityFeed({ entries }: { entries: Entry[] }) {
  return (
    <section className="section">
      <h2>🕒 Aaj ka hisaab</h2>
      <div className="list">
        {entries.length === 0 ? <div className="empty">Abhi koi entry nahi</div> : entries.map((e) => <EntryRow key={e.id} e={e} />)}
      </div>
    </section>
  );
}

export function CheckTray({ items }: { items: CheckItem[] }) {
  if (items.length === 0) return null;
  return (
    <section className="section">
      <h2>
        🔎 Check karo <span className="badge">{items.length}</span>
      </h2>
      <div className="list">
        {items.map((it) => (
          <div className="row" key={it.id} style={{ flexDirection: "column", alignItems: "stretch" }}>
            <div className="sub">
              {new Date(it.created_at).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", hour12: false })} ·{" "}
              {it.reason}
            </div>
            <div className="title">“{it.transcript}”</div>
            {it.card && (
              <div style={{ background: "var(--surface-2)", borderRadius: 12, padding: "4px 10px" }}>
                <b>{it.card.title}</b>
                <CardBody card={it.card} />
                {it.card.total !== null && <div style={{ textAlign: "right", fontWeight: 800 }}>{rupees(it.card.total)}</div>}
              </div>
            )}
            <div style={{ display: "flex", gap: 8, justifyContent: "flex-end" }}>
              {it.card && (
                <button className="row-btn ok" onClick={() => void voice.action(() => api.checkApprove(it.id))}>
                  ✓ Sahi, likho
                </button>
              )}
              <button className="row-btn danger" onClick={() => void voice.action(() => api.checkDismiss(it.id))}>
                ✕ Hatao
              </button>
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}
