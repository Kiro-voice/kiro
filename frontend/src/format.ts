export function rupees(n: number | null | undefined): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return "—";
  const rounded = Math.round(n * 100) / 100;
  return `₹${rounded.toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
}

export function qty(n: number, unit: string): string {
  const v = Math.round(n * 1000) / 1000;
  return `${v.toLocaleString("en-IN")} ${unit}`.trim();
}

export function timeLabel(iso: string): string {
  try {
    return new Date(iso).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", hour12: false });
  } catch {
    return "";
  }
}

export const PAY_LABEL: Record<string, string> = { cash: "💵 Cash", upi: "📱 UPI", udhaar: "📒 Udhaar" };

export const FLAG_LABEL: Record<string, string> = {
  confusable_number: "Number dhyan se",
  large_total: "Bada amount",
  price_deviation: "Daam alag hai",
  oversell: "Stock se zyada",
  offline: "Offline se aaya",
};

export function todayKey(): string {
  const d = new Date();
  return `${d.getFullYear()}-${d.getMonth() + 1}-${d.getDate()}`;
}
