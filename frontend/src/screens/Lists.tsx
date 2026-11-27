import { useEffect, useState } from "react";
import { api } from "../api";
import { EntryRow } from "../components/Feed";
import { qty, rupees } from "../format";
import { useStore } from "../store";
import type { Customer, Entry, Product, RestockItem } from "../types";

/** Fetch on mount and again after every snapshot change (turns + SSE). */
function useLive<T>(load: () => Promise<T>, initial: T): [T, boolean] {
  const version = useStore((s) => s.version);
  const [data, setData] = useState<T>(initial);
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    let alive = true;
    load()
      .then((d) => alive && setData(d))
      .catch(() => undefined)
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [version]);
  return [data, loading];
}

export function StockScreen() {
  const [products, loading] = useLive<Product[]>(api.products, []);
  const [q, setQ] = useState("");
  const shown = products
    .filter((p) => !q || p.name.toLowerCase().includes(q.toLowerCase()) || p.aliases.some((a) => a.toLowerCase().includes(q.toLowerCase())))
    .sort((a, b) => Number(b.stock <= b.low_stock_threshold) - Number(a.stock <= a.low_stock_threshold) || a.name.localeCompare(b.name));
  return (
    <>
      <div className="type-row">
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="🔍 Saaman dhoondo" aria-label="Search" />
      </div>
      <section className="section">
        <h2>📦 Stock</h2>
        <div className="list">
          {loading && products.length === 0 && <div className="empty">Load ho raha hai…</div>}
          {!loading && shown.length === 0 && <div className="empty">Kuch nahi mila</div>}
          {shown.map((p) => {
            const low = p.stock <= p.low_stock_threshold;
            return (
              <div className={`row${low ? " low" : ""}`} key={p.id}>
                <div className="grow">
                  <div className="title">{p.name}</div>
                  <div className="sub">
                    {rupees(p.price)} / {p.unit}
                    {low && " · kam hai"}
                  </div>
                </div>
                <div className="amt">{qty(p.stock, p.unit)}</div>
              </div>
            );
          })}
        </div>
      </section>
    </>
  );
}

export function BikriScreen() {
  const [sales, loading] = useLive<Entry[]>(() => api.entries({ type: "sale", days: 1 }), []);
  const active = sales.filter((e) => e.status === "active");
  const total = active.reduce((n, e) => n + e.total, 0);
  const by = (m: string) => active.filter((e) => e.payment_mode === m).reduce((n, e) => n + e.total, 0);
  return (
    <>
      <div className="total-bar">
        <span>Aaj ki bikri</span>
        <span>{rupees(total)}</span>
      </div>
      <div className="tiles">
        <div className="tile">
          <div className="ico">💵</div>
          <div className="val">{rupees(by("cash"))}</div>
          <div className="lbl">Cash</div>
        </div>
        <div className="tile">
          <div className="ico">📱</div>
          <div className="val">{rupees(by("upi"))}</div>
          <div className="lbl">UPI</div>
        </div>
        <div className="tile">
          <div className="ico">📒</div>
          <div className="val">{rupees(by("udhaar"))}</div>
          <div className="lbl">Udhaar</div>
        </div>
      </div>
      <section className="section">
        <h2>🛒 Bikri ({active.length})</h2>
        <div className="list">
          {loading && sales.length === 0 && <div className="empty">Load ho raha hai…</div>}
          {!loading && sales.length === 0 && <div className="empty">Aaj abhi koi bikri nahi</div>}
          {sales.map((e) => (
            <EntryRow key={e.id} e={e} />
          ))}
        </div>
      </section>
    </>
  );
}

export function KhataScreen() {
  const [customers, loading] = useLive<Customer[]>(api.customers, []);
  const [open, setOpen] = useState<Customer | null>(null);
  const [entries, setEntries] = useState<Entry[] | null>(null);
  const version = useStore((s) => s.version);

  useEffect(() => {
    if (!open) return;
    let alive = true;
    api
      .entries({ days: 30 })
      .then((all) => alive && setEntries(all.filter((e) => e.customer?.id === open.id)))
      .catch(() => alive && setEntries([]));
    return () => {
      alive = false;
    };
  }, [open, version]);

  const sorted = [...customers].sort((a, b) => b.balance - a.balance);
  const total = customers.reduce((n, c) => n + Math.max(0, c.balance), 0);
  const current = open ? customers.find((c) => c.id === open.id) ?? open : null;

  if (current) {
    return (
      <>
        <button className="secondary" onClick={() => (setOpen(null), setEntries(null))}>
          ← Sab khaate
        </button>
        <div className="total-bar">
          <span>👤 {current.name}</span>
          <span style={{ color: current.balance > 0 ? "var(--danger)" : "var(--ok)" }}>{rupees(current.balance)}</span>
        </div>
        {current.phone && <div style={{ color: "var(--muted)" }}>📞 {current.phone}</div>}
        <section className="section">
          <h2>📒 Last 30 din</h2>
          <div className="list">
            {entries === null && <div className="empty">Load ho raha hai…</div>}
            {entries?.length === 0 && <div className="empty">Koi entry nahi</div>}
            {entries?.map((e) => (
              <EntryRow key={e.id} e={e} />
            ))}
          </div>
        </section>
      </>
    );
  }

  return (
    <>
      <div className="total-bar">
        <span>Kul udhaar</span>
        <span>{rupees(total)}</span>
      </div>
      <section className="section">
        <h2>📒 Khata</h2>
        <div className="list">
          {loading && customers.length === 0 && <div className="empty">Load ho raha hai…</div>}
          {!loading && customers.length === 0 && <div className="empty">Koi grahak nahi</div>}
          {sorted.map((c) => (
            <button className="row" key={c.id} style={{ width: "100%", textAlign: "left" }} onClick={() => setOpen(c)}>
              <span style={{ fontSize: 24 }}>👤</span>
              <div className="grow">
                <div className="title">{c.name}</div>
                {c.phone && <div className="sub">{c.phone}</div>}
              </div>
              <div className="amt" style={{ color: c.balance > 0 ? "var(--danger)" : "var(--muted)" }}>
                {rupees(c.balance)}
              </div>
              <span aria-hidden>›</span>
            </button>
          ))}
        </div>
      </section>
    </>
  );
}

export function RestockScreen() {
  const [items, loading] = useLive<RestockItem[]>(api.restock, []);
  return (
    <section className="section">
      <h2>
        🚚 Mangwana hai <span className="pill">live</span>
      </h2>
      <div className="list">
        {loading && items.length === 0 && <div className="empty">Load ho raha hai…</div>}
        {!loading && items.length === 0 && <div className="empty">Sab stock theek hai 👍</div>}
        {items.map((r) => (
          <div className="row low" key={r.product_id}>
            <div className="grow">
              <div className="title">{r.name}</div>
              <div className="sub">
                Bacha: {qty(r.stock, r.unit)} · limit {qty(r.threshold, r.unit)}
              </div>
            </div>
            <div className="amt">+{qty(r.suggested_qty, r.unit)}</div>
          </div>
        ))}
      </div>
    </section>
  );
}
