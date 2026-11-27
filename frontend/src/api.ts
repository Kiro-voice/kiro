import type {
  Config,
  Customer,
  Entry,
  Lang,
  ManualRequest,
  Mode,
  Product,
  RestockItem,
  Snapshot,
  Summary,
  TurnMeta,
  TurnResponse,
} from "./types";

const TOKEN_KEY = "kiro.token";
const DEFAULT_TOKEN = "dev-shop-token";

export function getToken(): string {
  try {
    return localStorage.getItem(TOKEN_KEY) || DEFAULT_TOKEN;
  } catch {
    return DEFAULT_TOKEN;
  }
}

export function setToken(token: string): void {
  try {
    localStorage.setItem(TOKEN_KEY, token.trim() || DEFAULT_TOKEN);
  } catch {
    /* storage unavailable: token stays default for this session */
  }
}

/** HTTP error from the backend (has a status code). */
export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

/** The request never reached the backend (offline, DNS, server down). */
export class NetworkError extends Error {}

type Listener = (status: number) => void;
const authListeners = new Set<Listener>();
export function onAuthError(fn: Listener): () => void {
  authListeners.add(fn);
  return () => authListeners.delete(fn);
}

async function request(method: string, path: string, body?: BodyInit | object): Promise<Response> {
  const headers: Record<string, string> = { Authorization: `Bearer ${getToken()}` };
  let payload: BodyInit | undefined;
  if (body instanceof FormData || body instanceof Blob) {
    payload = body;
  } else if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }
  let res: Response;
  try {
    res = await fetch(`/api${path}`, { method, headers, body: payload });
  } catch (err) {
    throw new NetworkError(err instanceof Error ? err.message : "network error");
  }
  if (res.status === 401 || res.status === 403) {
    authListeners.forEach((fn) => fn(res.status));
  }
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const j = await res.json();
      detail = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail ?? j);
    } catch {
      /* non-JSON error body */
    }
    // A proxy with the backend down answers 502/504: treat like being offline.
    if (res.status === 502 || res.status === 503 || res.status === 504) {
      throw new NetworkError(detail);
    }
    throw new ApiError(res.status, detail);
  }
  return res;
}

async function json<T>(method: string, path: string, body?: BodyInit | object): Promise<T> {
  const res = await request(method, path, body);
  return (await res.json()) as T;
}

export const api = {
  config: () => json<Config>("GET", "/config"),
  putShop: (patch: { language?: Lang; name?: string }) => json<Snapshot>("PUT", "/shop", patch),
  state: () => json<Snapshot>("GET", "/state"),
  products: () => json<Product[]>("GET", "/products"),
  customers: () => json<Customer[]>("GET", "/customers"),
  entries: (opts: { type?: "sale" | "stock_in" | "payment"; days?: number } = {}) => {
    const q = new URLSearchParams();
    if (opts.type) q.set("type", opts.type);
    q.set("days", String(opts.days ?? 1));
    return json<Entry[]>("GET", `/entries?${q.toString()}`);
  },
  restock: () => json<RestockItem[]>("GET", "/restock"),
  summary: () => json<Summary>("GET", "/summary"),

  turnAudio: (wav: Blob, meta: TurnMeta) => {
    const fd = new FormData();
    fd.append("audio", wav, "turn.wav");
    fd.append("meta", JSON.stringify(meta));
    return json<TurnResponse>("POST", "/turn/audio", fd);
  },
  turnText: (text: string, meta: TurnMeta) => json<TurnResponse>("POST", "/turn/text", { text, ...meta }),
  flush: () => json<TurnResponse>("POST", "/turn/flush", {}),

  cardConfirm: (id: string) => json<TurnResponse>("POST", `/card/${encodeURIComponent(id)}/confirm`),
  cardCancel: (id: string) => json<TurnResponse>("POST", `/card/${encodeURIComponent(id)}/cancel`),
  cardTimeout: (id: string) => json<TurnResponse>("POST", `/card/${encodeURIComponent(id)}/timeout`),
  questionAnswer: (option_id: string) => json<TurnResponse>("POST", "/question/answer", { option_id }),
  questionTimeout: () => json<TurnResponse>("POST", "/question/timeout"),
  checkApprove: (id: string) => json<TurnResponse>("POST", `/check/${encodeURIComponent(id)}/approve`),
  checkDismiss: (id: string) => json<TurnResponse>("POST", `/check/${encodeURIComponent(id)}/dismiss`),
  undo: (id: string) => json<TurnResponse>("POST", `/entries/${encodeURIComponent(id)}/undo`),
  setMode: (mode: Mode) => json<Snapshot>("POST", "/mode", { mode }),
  manual: (req: ManualRequest) => json<TurnResponse>("POST", "/manual", req),

  /** Returns WAV/MP3 bytes, or null when the server has no TTS provider (204). */
  tts: async (text: string, language: Lang): Promise<Blob | null> => {
    const res = await request("POST", "/tts", { text, language });
    if (res.status === 204) return null;
    return await res.blob();
  },

  eventsUrl: () => `/api/events?token=${encodeURIComponent(getToken())}`,
};
