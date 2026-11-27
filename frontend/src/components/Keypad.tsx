import { useEffect, useState } from "react";
import { api } from "../api";
import { rupees } from "../format";
import { setState, toast } from "../store";
import type { Customer, ManualRequest, PaymentMode, Product } from "../types";
import { voice } from "../voice/controller";

type Action = ManualRequest["action"];
type Target = "qty" | "price" | "amount";

const ACTIONS: { id: Action; label: string }[] = [
  { id: "sale", label: "🛒 Bikri" },
  { id: "stock_in", label: "📦 Stock aaya" },
  { id: "payment", label: "💰 Payment" },
];

/** Tap-button + number-pad fallback after two failed voice tries. Still goes through read-back. */
export function KeypadSheet() {
  const [products, setProducts] = useState<Product[]>([]);
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [action, setAction] = useState<Action>("sale");
  const [productId, setProductId] = useState<string | null>(null);
  const [customerId, setCustomerId] = useState<string | null>(null);
  const [mode, setMode] = useState<PaymentMode>("cash");
  const [target, setTarget] = useState<Target>("qty");
  const [vals, setVals] = useState<Record<Target, string>>({ qty: "", price: "", amount: "" });
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.products().then(setProducts).catch(() => toast("Products load nahi hue", "error"));
    api.customers().then(setCustomers).catch(() => undefined);
  }, []);

  useEffect(() => {
    setTarget(action === "payment" ? "amount" : "qty");
  }, [action]);

  const close = () => setState({ keypadOpen: false });
  const product = products.find((p) => p.id === productId) ?? null;

  const press = (k: string) =>
    setVals((v) => {
      const cur = v[target];
      if (k === "⌫") return { ...v, [target]: cur.slice(0, -1) };
      if (k === "." && cur.includes(".")) return v;
      if (cur.length >= 8) return v;
      return { ...v, [target]: cur + k };
    });

  const needCustomer = action === "payment" || (action === "sale" && mode === "udhaar");
  const ready =
    action === "payment"
      ? !!customerId && parseFloat(vals.amount) > 0
      : !!productId && parseFloat(vals.qty) > 0 && (!needCustomer || !!customerId);

  const submit = async () => {
    const req: ManualRequest = { action };
    if (action === "payment") {
      req.customer_id = customerId!;
      req.amount = parseFloat(vals.amount);
      req.payment_mode = mode === "udhaar" ? "cash" : mode;
    } else {
      req.product_id = productId!;
      req.qty = parseFloat(vals.qty);
      if (vals.price) req.unit_price = parseFloat(vals.price);
      if (action === "sale") {
        req.payment_mode = mode;
        if (mode === "udhaar") req.customer_id = customerId!;
      }
    }
    setBusy(true);
    await voice.action(() => api.manual(req));
    setBusy(false);
    close();
  };

  return (
    <div className="scrim" onClick={close}>
      <div className="sheet" onClick={(e) => e.stopPropagation()} role="dialog" aria-label="Button se likho">
        <div className="sheet-head">
          <h2>🔢 Button se likho</h2>
          <button className="icon-btn" onClick={close} aria-label="Band karo">
            ✕
          </button>
        </div>

        <div className="chips">
          {ACTIONS.map((a) => (
            <button key={a.id} className={`chip${action === a.id ? " on" : ""}`} onClick={() => setAction(a.id)}>
              {a.label}
            </button>
          ))}
        </div>

        {action !== "payment" && (
          <div className="grid-products">
            {products.map((p) => (
              <button key={p.id} className={productId === p.id ? "on" : ""} onClick={() => setProductId(p.id)}>
                {p.name}
                <div style={{ fontSize: 13, color: "var(--muted)" }}>{rupees(p.price)}</div>
              </button>
            ))}
          </div>
        )}

        {action !== "stock_in" && (
          <div className="chips">
            {(action === "payment" ? (["cash", "upi"] as PaymentMode[]) : (["cash", "upi", "udhaar"] as PaymentMode[])).map((m) => (
              <button key={m} className={`chip${mode === m ? " on" : ""}`} onClick={() => setMode(m)}>
                {m === "cash" ? "💵 Cash" : m === "upi" ? "📱 UPI" : "📒 Udhaar"}
              </button>
            ))}
          </div>
        )}

        {needCustomer && (
          <div className="chips">
            {customers.map((c) => (
              <button key={c.id} className={`chip${customerId === c.id ? " on" : ""}`} onClick={() => setCustomerId(c.id)}>
                👤 {c.name}
              </button>
            ))}
          </div>
        )}

        <div className="chips">
          {action === "payment" ? (
            <button className="chip on">₹ Amount</button>
          ) : (
            <>
              <button className={`chip${target === "qty" ? " on" : ""}`} onClick={() => setTarget("qty")}>
                Kitne {product ? `(${product.unit})` : ""}
              </button>
              <button className={`chip${target === "price" ? " on" : ""}`} onClick={() => setTarget("price")}>
                Daam ₹ (optional)
              </button>
            </>
          )}
        </div>
        <div className="num-display">
          {target === "amount" || target === "price" ? "₹" : ""}
          {vals[target] || "0"}
        </div>
        <div className="numpad">
          {["1", "2", "3", "4", "5", "6", "7", "8", "9", ".", "0", "⌫"].map((k) => (
            <button key={k} onClick={() => press(k)}>
              {k}
            </button>
          ))}
        </div>
        <button className="primary" disabled={!ready || busy} onClick={() => void submit()}>
          Aage →
        </button>
      </div>
    </div>
  );
}
