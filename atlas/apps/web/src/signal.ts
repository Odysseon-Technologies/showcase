import { createContext, useContext, useEffect } from "react";

import { formatQty } from "./format";

/**
 * What the linework above a page counts. All lines together are the whole. The part that is in order is blue, the part
 * that needs work is amber. The page also states the figure in words, so nobody has to count lines.
 */
export interface Signal {
  /** 0 to 1, the part that is in order. */
  share: number;
  /** "118 of 120" */
  value: string;
  /** "stock counts are fresh" */
  text: string;
}

export const SignalContext = createContext<(signal: Signal | null) => void>(() => undefined);

/** Gives the page's figure to the linework for as long as the page shows it. Null leaves the lines plain. */
export function useSignal(good: number | null | undefined, total: number | null | undefined, text: string, value?: string): void {
  const publish = useContext(SignalContext);
  const known = typeof good === "number" && typeof total === "number" && total > 0;
  const share = known ? Math.max(0, Math.min(1, good / total)) : null;
  const shown = value ?? (known ? `${formatQty(good)} of ${formatQty(total)}` : "");
  useEffect(() => {
    publish(share === null ? null : { share, value: shown, text });
    return () => publish(null);
  }, [publish, share, shown, text]);
}

/** How many of the lines are blue. A small problem still colours one line, and so does a small success. */
export function linesInOrder(share: number, lines: number): number {
  if (share <= 0) return 0;
  if (share >= 1) return lines;
  return Math.max(1, Math.min(lines - 1, Math.round(share * lines)));
}
