import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { fail, mockApi, renderPage } from "../test/mockApi";
import Settings from "./Settings";

const SETTINGS = {
  tenant: {
    id: 1, slug: "demo", name: "Northwind Distribution", currency: "INR", timezone: "Asia/Kolkata", second_factor_required: false,
    industry_pack: {
      key: "general", label: "General distribution", demand_grain: "daily", default_horizon_days: 28, review_interval_days: 7,
      service_buffer_days: 3, allowed_units: ["unit", "kg"], perishable: false, notes: "Daily demand.",
    },
  },
  default_policy: null,
  policy_overrides: [
    { id: 8, sku_id: 1, sku_code: "SKU-001", location_id: null, location_code: null, review_interval_days: 3, service_buffer_days: "1.50" },
  ],
  supplier_items: [
    { id: 1, supplier_code: "SUP", sku_code: "SKU-001", lead_time_days: 5, moq: 12, pack_qty: 6, unit_cost: "28.00", currency: "INR", capacity_qty: null },
  ],
  calendar_events: [{ id: 3, date: "2026-11-08", kind: "holiday", name: "Diwali", known_at: "2026-01-01", location_id: null, location_code: null }],
  members: [{ user_id: 1, email: "admin@demo.test", role: "admin" }],
};

test("an admin saves the policy and the page shows the stored value", async () => {
  let settings: unknown = SETTINGS;
  const calls = mockApi({
    "GET /settings": () => settings,
    "GET /members": [],
    "PUT /settings/policy": () => {
      settings = { ...SETTINGS, default_policy: { ...SETTINGS.policy_overrides[0], id: 9, sku_id: null, sku_code: null, review_interval_days: 14, service_buffer_days: "3.00" } };
      return {};
    },
  });
  renderPage(<Settings />, { role: "admin" });
  expect(await screen.findByText("Default of the General distribution pack")).toBeInTheDocument();
  const form = within(screen.getByRole("form", { name: "Policy of the workspace" }));
  fireEvent.change(form.getByRole("spinbutton", { name: "Days between orders" }), { target: { value: "14" } });
  fireEvent.click(screen.getByRole("button", { name: "Save policy" }));
  expect(await screen.findByText("Set by this workspace")).toBeInTheDocument();
  expect(screen.getByRole("group", { name: "Days between orders" })).toHaveTextContent("14");
  expect(calls.find((call) => call.route === "PUT /settings/policy")?.body).toEqual({ review_interval_days: 14, service_buffer_days: "3" });
});

test("an admin removes an event, and a refusal is shown", async () => {
  const calls = mockApi({ "GET /settings": SETTINGS, "GET /members": [], "DELETE /settings/calendar-events/3": fail(404, "Calendar event not found") });
  renderPage(<Settings />, { role: "admin" });
  fireEvent.click(await screen.findByRole("button", { name: "Remove Diwali" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Calendar event not found");
  await waitFor(() => expect(calls.some((call) => call.route.startsWith("DELETE"))).toBe(true));
});

test("other roles can read everything and change nothing", async () => {
  mockApi({ "GET /settings": SETTINGS });
  renderPage(<Settings />, { role: "planner" });
  expect(await screen.findByText("Only a workspace admin can change these settings.")).toBeInTheDocument();
  expect(screen.getByText("Diwali")).toBeInTheDocument();
  expect(screen.getByText("No limit")).toBeInTheDocument();
  expect(screen.getAllByRole("button").map((button) => button.textContent)).toEqual(["Change password", "Set up two-step sign-in"]);
});

test("anyone can change their own password, after typing the new one twice", async () => {
  const calls = mockApi({ "GET /settings": SETTINGS, "POST /auth/password": {} });
  renderPage(<Settings />, { role: "viewer" });
  const fill = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
  await screen.findByText("Your password");
  fill("Current password", "old-password-1");
  fill("New password (12 or more)", "new-password-22");
  fill("Repeat new password", "different");
  fireEvent.click(screen.getByRole("button", { name: "Change password" }));
  expect(await screen.findByRole("status")).toHaveTextContent("The two new passwords differ.");
  expect(calls.some((call) => call.route === "POST /auth/password")).toBe(false);
  fill("Repeat new password", "new-password-22");
  fireEvent.click(screen.getByRole("button", { name: "Change password" }));
  await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Password changed."));
  expect(calls.find((call) => call.route === "POST /auth/password")?.body).toEqual({ current_password: "old-password-1", new_password: "new-password-22" });
});

test("an admin sets an exception for one SKU, and an event for one location", async () => {
  const calls = mockApi({
    "GET /settings": SETTINGS,
    "GET /members": [],
    "GET /skus": { total: 1, items: [{ id: 5, code: "SKU-005", name: "Tape" }] },
    "GET /locations": { items: [{ id: 7, code: "WH-01", name: "Pune" }] },
    "PUT /settings/policy": {},
    "POST /settings/calendar-events": {},
  });
  renderPage(<Settings />, { role: "admin" });
  const exception = await screen.findByRole("form", { name: "Policy exception" });
  const fields = within(exception);
  await fields.findByRole("option", { name: "SKU-005 · Tape" });
  fireEvent.submit(exception);
  expect(fields.getByRole("alert")).toHaveTextContent("Choose a SKU, a location or both.");
  expect(calls.some((call) => call.route.startsWith("PUT"))).toBe(false);

  fireEvent.change(fields.getByLabelText("SKU"), { target: { value: "5" } });
  fireEvent.change(fields.getByLabelText("Safety stock (days)"), { target: { value: "6" } });
  fireEvent.submit(exception);
  await waitFor(() =>
    expect(calls.find((call) => call.route.startsWith("PUT"))?.body).toEqual({ sku_id: 5, location_id: null, review_interval_days: 7, service_buffer_days: "6" }),
  );

  const event = screen.getByRole("form", { name: "New event" });
  const inputs = within(event);
  await inputs.findByRole("option", { name: "WH-01 · Pune" });
  fireEvent.change(inputs.getByLabelText("Date"), { target: { value: "2026-12-25" } });
  fireEvent.change(inputs.getByLabelText("Event name"), { target: { value: "Closed" } });
  fireEvent.change(inputs.getByLabelText("Known since"), { target: { value: "2026-12-01" } });
  fireEvent.change(inputs.getByLabelText("Location"), { target: { value: "7" } });
  fireEvent.submit(event);
  await waitFor(() => expect(calls.find((call) => call.route.startsWith("POST"))?.body).toMatchObject({ name: "Closed", location_id: 7 }));
});
