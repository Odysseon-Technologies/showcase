import { render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import { FlowLines } from "./components/FlowLines";
import { SignalContext, linesInOrder, useSignal } from "./signal";

function Page({ good, total }: { good?: number; total?: number }) {
  useSignal(good, total, "stock counts are fresh");
  return <p>page</p>;
}

test("a page gives its figure to the linework and takes it back when it closes", () => {
  const publish = vi.fn();
  const { rerender, unmount } = render(<SignalContext.Provider value={publish}><Page good={90} total={120} /></SignalContext.Provider>);
  expect(publish).toHaveBeenLastCalledWith({ share: 0.75, value: "90 of 120", text: "stock counts are fresh" });
  rerender(<SignalContext.Provider value={publish}><Page good={0} total={0} /></SignalContext.Provider>);
  expect(publish).toHaveBeenLastCalledWith(null); // nothing to count is not a failure
  unmount();
  expect(publish).toHaveBeenLastCalledWith(null);
  expect(screen.queryByText("page")).toBeNull();
});

test("one problem among many is never rounded away", () => {
  expect(linesInOrder(1, 20)).toBe(20);
  expect(linesInOrder(0.999, 20)).toBe(19);
  expect(linesInOrder(0.001, 20)).toBe(1);
  expect(linesInOrder(0, 20)).toBe(0);
});

test("the lines that need work are marked", () => {
  const { container } = render(<FlowLines shapes={["orbit"]} lines={20} share={0.75} />);
  expect(container.querySelectorAll("path")).toHaveLength(20);
  expect(container.querySelectorAll("path.flow-work")).toHaveLength(5);
});
