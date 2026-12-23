import { useEffect, useId, useRef } from "react";
import type { ReactNode } from "react";

import { Button } from "./ui";

export interface DialogProps {
  title: string;
  onClose: () => void;
  children: ReactNode;
}

/** A modal that is open while it is mounted. The browser traps focus, closes it on Escape and returns focus after. */
export function Dialog({ title, onClose, children }: DialogProps) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  useEffect(() => {
    const dialog = ref.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, []);

  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
    >
      <header className="panel-head">
        <h2 id={titleId}>{title}</h2>
        <Button variant="ghost" onClick={onClose}>
          Close
        </Button>
      </header>
      {children}
    </dialog>
  );
}
