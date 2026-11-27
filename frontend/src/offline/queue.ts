// IndexedDB queue for turns captured while offline. Drained in order on reconnect.
import type { TurnMeta } from "../types";

export interface QueuedTurn {
  id?: number;
  wav: Blob | null;
  text: string | null;
  meta: TurnMeta;
  created: number;
}

const DB = "kiro";
const STORE = "turn_queue";

function open(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB, 1);
    req.onupgradeneeded = () => {
      if (!req.result.objectStoreNames.contains(STORE)) {
        req.result.createObjectStore(STORE, { keyPath: "id", autoIncrement: true });
      }
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

async function tx<T>(mode: IDBTransactionMode, fn: (s: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  const db = await open();
  return new Promise<T>((resolve, reject) => {
    const t = db.transaction(STORE, mode);
    const req = fn(t.objectStore(STORE));
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
    t.oncomplete = () => db.close();
  });
}

export const offlineQueue = {
  add: (item: QueuedTurn) => tx("readwrite", (s) => s.add(item)),
  all: () => tx<QueuedTurn[]>("readonly", (s) => s.getAll() as IDBRequest<QueuedTurn[]>),
  remove: (id: number) => tx("readwrite", (s) => s.delete(id)),
  count: async (): Promise<number> => {
    try {
      return await tx<number>("readonly", (s) => s.count());
    } catch {
      return 0;
    }
  },
};
