import { useState } from "react";
import type { ReactNode } from "react";

import { FlowLines } from "./FlowLines";
import type { FlowShape } from "./FlowLines";

const SHAPES: readonly FlowShape[] = ["river", "pinch", "orbit", "converge"];

/** Movement that does not end by itself needs a way to stop it. */
export function MotionButton({ paused, onChange }: { paused: boolean; onChange: (paused: boolean) => void }) {
  return (
    <button type="button" className="motion-button" onClick={() => onChange(!paused)}>
      {paused ? "Play motion" : "Pause motion"}
    </button>
  );
}

/** The two-part page round every sign-in form: the form on one side, the linework on the other. */
export function AuthFrame({ children }: { children: ReactNode }) {
  const [paused, setPaused] = useState(false);
  return (
    <div className="login">
      <main className="login-form">{children}</main>
      <aside className="login-art" data-theme="dark" aria-label="Odysseon Technologies">
        <FlowLines shapes={SHAPES} paused={paused} lines={30} width={900} height={1000} />
        <p className="login-line">
          Set the destination.
          <br />
          We engineer the route.
        </p>
        <MotionButton paused={paused} onChange={setPaused} />
      </aside>
    </div>
  );
}
