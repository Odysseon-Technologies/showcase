import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { noteFor } from "../notes";
import { ExplainPage, HoverNotes } from "./HoverNotes";
import { Button, Field, Stat } from "./ui";

let open = false;
beforeEach(() => {
  vi.useFakeTimers();
  open = false;
  // jsdom has no popovers
  HTMLElement.prototype.showPopover = () => void (open = true);
  HTMLElement.prototype.hidePopover = () => void (open = false);
  const matches = Element.prototype.matches;
  vi.spyOn(Element.prototype, "matches").mockImplementation(function (this: Element, selector: string) {
    return selector === ":popover-open" ? open : matches.call(this, selector);
  });
});
afterEach(() => vi.useRealTimers());

const wait = () => {
  act(() => {
    vi.advanceTimersByTime(400);
  });
};

test("hovering a label shows its note, and Escape closes the note only", () => {
  const escaped = vi.fn();
  render(
    <div onKeyDown={escaped}>
      <Stat label="Forecast age" value="3 days" />
      <HoverNotes />
    </div>,
  );
  fireEvent.pointerOver(screen.getByText("Forecast age"));
  expect(open).toBe(false); // not before the pointer rests
  wait();
  expect(open).toBe(true);
  expect(document.querySelector("[role=tooltip]")).toHaveTextContent(noteFor("Forecast age")!);
  fireEvent.keyDown(screen.getByText("3 days"), { key: "Escape" });
  expect(open).toBe(false);
  expect(escaped).not.toHaveBeenCalled();
});

test("reaching a field with the keyboard shows the note of its label", () => {
  render(
    <>
      <Field label="Budget">
        <input />
      </Field>
      <HoverNotes />
    </>,
  );
  fireEvent.keyDown(document.body, { key: "Tab" });
  fireEvent.focusIn(screen.getByLabelText("Budget"));
  wait();
  expect(document.querySelector("[role=tooltip]")).toHaveTextContent(noteFor("Budget")!);
  expect(screen.getByLabelText("Budget")).toHaveAccessibleDescription(noteFor("Budget"));
  fireEvent.keyDown(document.body, { key: "Tab" });
  expect(screen.getByLabelText("Budget")).not.toHaveAttribute("aria-describedby");
});

test("a button carries its note for screen readers, and the page can list all notes", () => {
  render(
    <div className="workspace">
      <Button>New plan</Button>
      <Button>Something else</Button>
      <ExplainPage />
    </div>,
  );
  expect(screen.getByRole("button", { name: "New plan" })).toHaveAttribute("aria-description", noteFor("New plan"));
  expect(screen.getByRole("button", { name: "Something else" })).not.toHaveAttribute("data-note");
  fireEvent.click(screen.getByRole("button", { name: "Explain this page" }));
  expect(screen.getByRole("term")).toHaveTextContent("New plan");
});
