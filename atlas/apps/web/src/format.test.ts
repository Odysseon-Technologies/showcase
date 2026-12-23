import { expect, test } from "vitest";

import { count, formatDate } from "./format";

test("a plain date never moves, a moment shows the local day", () => {
  expect(formatDate("2026-12-05")).toBe("05 Dec 2026");
  const justAfterMidnight = new Date(2026, 11, 24, 0, 30);
  expect(formatDate(justAfterMidnight.toISOString())).toBe("24 Dec 2026");
  expect(formatDate(null)).toBe("N/A");
});

test("one thing is not written as many", () => {
  expect([count(1, "row"), count(0, "row"), count(1440, "row")]).toEqual(["1 row", "0 rows", "1,440 rows"]);
});
