import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import { mockApi, renderPage } from "../test/mockApi";
import type { MockCall } from "../test/mockApi";
import { Members } from "./Members";
import type { Member } from "./Members";

const ADMIN_MEMBERS: Member[] = [
  { user_id: 1, email: "admin@demo.test", role: "admin", active: true, status: "active", second_factor: true },
  { user_id: 2, email: "planner@demo.test", role: "planner", active: true, status: "active", second_factor: true },
];

test("adding a member shows the full link in a dialog with Copy and delivery rules", async () => {
  const writeText = vi.fn(async () => undefined);
  Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
  let members = [...ADMIN_MEMBERS];

  const calls = mockApi({
    "GET /members": () => members,
    "POST /members": () => {
      members = [
        ...members,
        { user_id: 3, email: "new@demo.test", role: "viewer", active: true, status: "invited", second_factor: false },
      ];
      return { user_id: 3, link_path: "/set-password#workspace=demo&token=abc123", expires_at: "2026-12-26T00:00:00Z" };
    },
  });

  renderPage(<Members editable members={[]} secondFactorRequired={false} onRuleChanged={vi.fn()} />, { role: "admin" });

  await screen.findByText("planner@demo.test");
  const addForm = within(screen.getByRole("form", { name: "Add person" }));
  fireEvent.change(addForm.getByLabelText("Email"), { target: { value: "new@demo.test" } });
  fireEvent.change(addForm.getByLabelText("Role"), { target: { value: "viewer" } });
  fireEvent.click(addForm.getByRole("button", { name: "Add person" }));

  const dialog = within(await screen.findByRole("dialog"));
  const expectedUrl = `${window.location.origin}/set-password#workspace=demo&token=abc123`;
  expect(dialog.getByText(expectedUrl)).toBeInTheDocument();
  expect(dialog.getByText(/works once.*72 hours/i)).toBeInTheDocument();
  expect(dialog.getByText(/ATLAS does not send it/i)).toBeInTheDocument();

  fireEvent.click(dialog.getByRole("button", { name: "Copy" }));
  await waitFor(() => expect(writeText).toHaveBeenCalledWith(expectedUrl));
  expect(calls.find((call) => call.route === "POST /members")?.body).toEqual({ email: "new@demo.test", role: "viewer" });
});

test("non-admin sees only the read-only table and no controls", async () => {
  const calls = mockApi({});
  renderPage(
    <Members
      editable={false}
      members={[
        { user_id: 1, email: "admin@demo.test", role: "admin" },
        { user_id: 2, email: "planner@demo.test", role: "planner" },
      ]}
      secondFactorRequired={false}
      onRuleChanged={vi.fn()}
    />,
    { role: "planner" },
  );

  expect(await screen.findByText("admin@demo.test")).toBeInTheDocument();
  expect(screen.getByText("planner@demo.test")).toBeInTheDocument();
  expect(screen.queryByRole("button")).toBeNull();
  expect(screen.queryByRole("checkbox")).toBeNull();
  expect(screen.queryByRole("combobox")).toBeNull();
  expect(calls).toHaveLength(0);
});

test("admin own row has no actions, and turning access off and resetting two-step confirm in the page", async () => {
  const confirmSpy = vi.spyOn(window, "confirm");
  let members = [...ADMIN_MEMBERS];
  const onRuleChanged = vi.fn();

  const calls = mockApi({
    "GET /members": () => members,
    "POST /members/2/second-factor/reset": () => {
      members = members.map((m) => (m.user_id === 2 ? { ...m, second_factor: false } : m));
      return {};
    },
    "PATCH /members/2": ({ body }: MockCall) => {
      const patch = body as { active?: boolean; role?: "planner" | "approver" };
      members = members.map((m) =>
        m.user_id === 2
          ? {
              ...m,
              ...(patch.role ? { role: patch.role } : {}),
              ...(patch.active === undefined ? {} : { active: patch.active, status: patch.active ? "active" : "off" }),
            }
          : m,
      );
      return members[1];
    },
    "PUT /members/second-factor-rule": {},
  });

  renderPage(<Members editable members={[]} secondFactorRequired={false} onRuleChanged={onRuleChanged} />, { role: "admin" });

  await screen.findByText("admin@demo.test");
  const ownRow = screen.getByText("admin@demo.test").closest("tr")!;
  expect(within(ownRow).queryByRole("button")).toBeNull();
  expect(within(ownRow).queryByRole("combobox")).toBeNull();

  const otherRow = screen.getByText("planner@demo.test").closest("tr")!;
  fireEvent.click(within(otherRow).getByRole("button", { name: "Reset two-step" }));
  const resetDialog = within(screen.getByRole("dialog"));
  fireEvent.click(resetDialog.getByRole("button", { name: "Reset two-step" }));
  await waitFor(() => expect(within(otherRow).getByText("No")).toBeInTheDocument());

  fireEvent.click(within(otherRow).getByRole("button", { name: "Turn off access" }));
  const offDialog = within(screen.getByRole("dialog"));
  fireEvent.click(offDialog.getByRole("button", { name: "Turn off access" }));
  await waitFor(() => expect(within(otherRow).getByRole("button", { name: "Turn on access" })).toBeInTheDocument());

  fireEvent.change(within(otherRow).getByLabelText("Role for planner@demo.test"), { target: { value: "approver" } });
  await waitFor(() => expect(within(otherRow).getByLabelText("Role for planner@demo.test")).toHaveValue("approver"));

  fireEvent.click(screen.getByLabelText("Everyone must use two-step sign-in"));
  await waitFor(() => expect(onRuleChanged).toHaveBeenCalled());
  expect(calls.find((call) => call.route === "PUT /members/second-factor-rule")?.body).toEqual({ required: true });
  expect(confirmSpy).not.toHaveBeenCalled();
});
