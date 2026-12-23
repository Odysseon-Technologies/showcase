import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { Dialog } from "./Dialog";
import { Button } from "./ui";

const SHOW_MS = 350;
const HIDE_MS = 150;
const GAP = 8;
const NOTE_ID = "hover-note";
const POPOVER = { popover: "manual" }; // React 18 passes it on but its types do not know it

/** The noted element for a hovered or focused one. A field shows its note when the keyboard reaches its input. */
function noted(target: EventTarget | null, focused: boolean): HTMLElement | null {
  if (!(target instanceof Element)) return null;
  const own = target.closest<HTMLElement>("[data-note]");
  return own ?? (focused ? (target.closest(".field")?.querySelector<HTMLElement>("[data-note]") ?? null) : null);
}

/**
 * Shows the note of whatever carries `data-note`. One element for the whole app, in the browser's top layer, so it also
 * works above a dialog. It stays while the pointer is on it, and Escape closes it without closing anything else.
 */
export function HoverNotes() {
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const note = box.current;
    if (!note || typeof note.showPopover !== "function") return;
    let timer = 0;
    let owner: HTMLElement | null = null;
    let byKeyboard = false;
    let described: Element | null = null;
    let escaped = false;

    const hide = () => {
      clearTimeout(timer);
      owner = null;
      described?.removeAttribute("aria-describedby");
      described = null;
      if (note.matches(":popover-open")) note.hidePopover();
    };
    const show = (element: HTMLElement, control?: Element) => {
      if (!element.isConnected) return;
      hide();
      owner = element;
      note.textContent = element.dataset.note ?? "";
      note.showPopover();
      // Buttons and links carry their note themselves. A field gets it here, so that it is also read aloud.
      if (control && control !== element && !control.hasAttribute("aria-describedby")) {
        control.setAttribute("aria-describedby", NOTE_ID);
        described = control;
      }
      const at = element.getBoundingClientRect();
      const { width, height } = note.getBoundingClientRect();
      const beside = element.closest(".rail") !== null && at.right + GAP + width < innerWidth && at.width < innerWidth / 3 && innerWidth > 768;
      const below = at.bottom + GAP + height < innerHeight;
      note.style.left = `${Math.max(GAP, Math.min(beside ? at.right + GAP : at.left, innerWidth - width - GAP))}px`;
      note.style.top = `${beside ? Math.min(at.top, innerHeight - height - GAP) : below ? at.bottom + GAP : Math.max(GAP, at.top - height - GAP)}px`;
    };
    const plan = (element: HTMLElement | null, delay: number, control?: Element) => {
      if (element === owner && element) return clearTimeout(timer);
      clearTimeout(timer);
      timer = window.setTimeout(() => (element ? show(element, control) : hide()), element ? delay : HIDE_MS);
    };

    const over = (event: PointerEvent) => {
      byKeyboard = false;
      if (event.target instanceof Node && note.contains(event.target)) return clearTimeout(timer);
      const touch = event.pointerType === "touch";
      // A tap on a button or link does its work. Its note would then lie over the result.
      if (touch && event.target instanceof Element && event.target.closest("a, button")) return hide();
      plan(noted(event.target, false), touch ? 0 : SHOW_MS);
    };
    const focus = (event: FocusEvent) => {
      if (byKeyboard && event.target instanceof Element) plan(noted(event.target, true), SHOW_MS, event.target);
    };
    const leave = () => plan(null, HIDE_MS);
    // Escape first closes the note. The dialog under it stays open until the next one.
    const cancel = (event: Event) => {
      if (!escaped) return;
      escaped = false;
      event.preventDefault();
      event.stopPropagation();
    };
    const key = (event: KeyboardEvent) => {
      byKeyboard = event.key === "Tab";
      escaped = event.key === "Escape" && note.matches(":popover-open");
      if (escaped) {
        event.preventDefault();
        event.stopPropagation();
      }
      hide();
    };
    const press = (event: PointerEvent) => {
      if (event.pointerType !== "touch") hide();
    };

    document.addEventListener("pointerover", over);
    document.addEventListener("focusin", focus);
    document.addEventListener("keydown", key, true);
    document.addEventListener("pointerdown", press, true);
    document.addEventListener("scroll", hide, true);
    document.addEventListener("cancel", cancel, true);
    document.documentElement.addEventListener("pointerleave", leave);
    window.addEventListener("blur", hide);
    return () => {
      clearTimeout(timer);
      document.removeEventListener("pointerover", over);
      document.removeEventListener("focusin", focus);
      document.removeEventListener("keydown", key, true);
      document.removeEventListener("pointerdown", press, true);
      document.removeEventListener("scroll", hide, true);
      document.removeEventListener("cancel", cancel, true);
      document.documentElement.removeEventListener("pointerleave", leave);
      window.removeEventListener("blur", hide);
    };
  }, []);

  return <div ref={box} id={NOTE_ID} className="hover-note" role="tooltip" {...POPOVER} />;
}

/** The notes of the page as a list, for people who use touch or the keyboard, or who want to read them all. */
export function ExplainPage() {
  const [notes, setNotes] = useState<[string, string][] | null>(null);
  const collect = () => {
    const found = new Map<string, string>();
    for (const item of document.querySelectorAll<HTMLElement>(".workspace [data-note]")) {
      const name = item.textContent?.trim();
      if (name && item.dataset.note) found.set(name, item.dataset.note);
    }
    setNotes([...found]);
  };
  return (
    <>
      <Button variant="ghost" onClick={collect}>
        Explain this page
      </Button>
      {/* Outside the dark frame, so the list has the theme of the page */}
      {notes
        ? createPortal(
            <Dialog title="What the words here mean" onClose={() => setNotes(null)}>
              {notes.length > 0 ? (
                <dl className="meanings notes-list">
                  {notes.map(([name, text]) => (
                    <div key={name}>
                      <dt>{name}</dt>
                      <dd>{text}</dd>
                    </div>
                  ))}
                </dl>
              ) : (
                <p>There is nothing to explain here yet. Import data first.</p>
              )}
            </Dialog>,
            document.body,
          )
        : null}
    </>
  );
}
