import { useCallback, useRef, useState } from "react";
import { getSettings, saveKeys } from "./api";
import type { KeyName, KeyStatus } from "./api";

export interface KeyStatusApi {
  status: KeyStatus | null;
  error: string | null;
  /** Increments after every successful save or delete. */
  revision: number;
  /** Fetches the status; resolves with it, or null when it failed or a newer update won. */
  load: () => Promise<KeyStatus | null>;
  save: (keys: Partial<Record<KeyName, string | null>>) => Promise<void>;
}

const msg = (e: unknown) => (e instanceof Error ? e.message : String(e));

export function useKeyStatus(): KeyStatusApi {
  const [status, setStatus] = useState<KeyStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [revision, setRevision] = useState(0);
  const issued = useRef(0);
  const applied = useRef(0);

  const apply = useCallback((ticket: number, s: KeyStatus): boolean => {
    if (ticket < applied.current) return false;
    applied.current = ticket;
    setStatus(s);
    setError(null);
    return true;
  }, []);

  const load = useCallback(async () => {
    const ticket = ++issued.current;
    try {
      const s = await getSettings();
      return apply(ticket, s) ? s : null;
    } catch (e) {
      if (ticket >= applied.current) setError(msg(e));
      return null;
    }
  }, [apply]);

  const save = useCallback(
    async (keys: Partial<Record<KeyName, string | null>>) => {
      const ticket = ++issued.current;
      const s = await saveKeys(keys);
      apply(ticket, s);
      setRevision((r) => r + 1);
    },
    [apply],
  );

  return { status, error, revision, load, save };
}
