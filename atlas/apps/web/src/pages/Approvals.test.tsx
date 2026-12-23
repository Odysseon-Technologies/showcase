import { fireEvent, screen, waitFor } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import type { Plan } from "../api/types";
import { PLAN } from "../test/fixtures";
import { fail, mockApi, renderPage } from "../test/mockApi";
import Approvals from "./Approvals";

const OTHERS_PLAN: Plan = { ...PLAN, created_by_user_id: 2, scenario_created_by_user_id: 2 };
const HISTORY = [
  { at: "2026-12-01T09:00:00Z", action: "plan.created", actor: "planner@demo.test", detail: {} },
  { at: "2026-12-01T09:30:00Z", action: "line.overridden", actor: "planner@demo.test", detail: { sku_code: "SKU-001", location_code: "WH-01", from_qty: 24, to_qty: 30, reason: "Festival order" } },
];

test("an approver confirms and the plan becomes approved", async () => {
  let plan = OTHERS_PLAN;
  mockApi({
    "GET /recommendation-runs": () => [plan],
    "GET /recommendation-runs/9/history": HISTORY,
    "POST /recommendation-runs/9/approve": () => (plan = { ...plan, status: "approved" }),
  });
  renderPage(<Approvals />, { role: "approver" });
  expect(await screen.findByText("Changed SKU-001 at WH-01 from 24 to 30: Festival order")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Approve" }));
  expect(screen.getByRole("dialog")).toHaveTextContent(/sends nothing to suppliers/);
  fireEvent.click(screen.getByRole("button", { name: "Approve plan" }));
  expect(await screen.findByRole("button", { name: "Export CSV" })).toBeInTheDocument();
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

test("a refusal by the API stays visible in the dialog", async () => {
  mockApi({
    "GET /recommendation-runs": [OTHERS_PLAN],
    "GET /recommendation-runs/9/history": HISTORY,
    "POST /recommendation-runs/9/approve": fail(403, "Someone who did not create or change this plan must approve it"),
  });
  renderPage(<Approvals />, { role: "approver" });
  fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
  fireEvent.click(screen.getByRole("button", { name: "Approve plan" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("must approve it");
  fireEvent.click(screen.getByRole("button", { name: "Load the current plan" }));
  fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
  expect(screen.queryByRole("alert")).not.toBeInTheDocument(); // an old refusal must not greet the next attempt
});

test("the approval names the version that was shown", async () => {
  const calls = mockApi({
    "GET /recommendation-runs": [{ ...OTHERS_PLAN, version: 3 }],
    "GET /recommendation-runs/9/history": HISTORY,
    "POST /recommendation-runs/9/approve": OTHERS_PLAN,
  });
  renderPage(<Approvals />, { role: "approver" });
  fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
  fireEvent.click(screen.getByRole("button", { name: "Approve plan" }));
  await waitFor(() => expect(calls.find((call) => call.route.endsWith("/approve"))?.body).toEqual({ version: 3 }));
});

test("a person who changed a line is told why they cannot approve", async () => {
  mockApi({
    "GET /recommendation-runs": [OTHERS_PLAN],
    "GET /recommendation-runs/9/history": HISTORY.map((event) => ({ ...event, actor_id: 1 })),
  });
  renderPage(<Approvals />, { role: "admin" });
  expect(await screen.findByText(/You changed this plan/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Approve" })).toBeDisabled();
});

test.each([
  ["their own plan", PLAN, /someone else must approve it/],
  ["a plan with their own settings", { ...OTHERS_PLAN, scenario_created_by_user_id: 1 }, /You chose the settings of this plan/],
  ["a plan older than the data", { ...OTHERS_PLAN, is_current: false }, /needs a new plan/],
])("nobody can approve %s", async (_, plan, reason) => {
  mockApi({ "GET /recommendation-runs": [plan], "GET /recommendation-runs/9/history": [] });
  renderPage(<Approvals />, { role: "admin" });
  expect(await screen.findByText(reason)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Approve" })).toBeDisabled();
});

test("a planner cannot approve but can export an approved plan", async () => {
  const create = vi.fn(() => "blob:x");
  vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: create, revokeObjectURL: vi.fn() }));
  const calls = mockApi({
    "GET /recommendation-runs": [{ ...PLAN, status: "approved" }],
    "GET /recommendation-runs/9/history": HISTORY,
    "GET /recommendation-runs/9/export.csv": "sku_code",
  });
  renderPage(<Approvals />);
  fireEvent.click(await screen.findByRole("button", { name: "Export CSV" }));
  await waitFor(() => expect(create).toHaveBeenCalled());
  expect(calls.some((call) => call.route === "GET /recommendation-runs/9/export.csv")).toBe(true);
  expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
});

test("no plans yet", async () => {
  mockApi({ "GET /recommendation-runs": [] });
  renderPage(<Approvals />, { role: "approver" });
  expect(await screen.findByText("No plan to approve")).toBeInTheDocument();
});
