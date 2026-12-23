import { useState } from "react";

export interface Action {
  busy: boolean;
  error: string | null;
  /** Run `work` once at a time. Resolves to true when it succeeded; otherwise `error` says why. */
  run: (work: () => Promise<void>) => Promise<boolean>;
  clear: () => void;
}

/** The busy and error state of a button that changes something on the server. */
export function useAction(): Action {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function run(work: () => Promise<void>): Promise<boolean> {
    if (busy) return false;
    setBusy(true);
    setError(null);
    try {
      await work();
      return true;
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Something went wrong. Try again.");
      return false;
    } finally {
      setBusy(false);
    }
  }

  return { busy, error, run, clear: () => setError(null) };
}
