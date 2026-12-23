import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, test, vi } from "vitest";

import App from "../App";
import { mockApi } from "../test/mockApi";

afterEach(() => {
  window.history.replaceState(null, "", "/");
});

test("set-password reads workspace and token from hash, removes the token from the address, and sets the password", async () => {
  window.history.replaceState(null, "", "/set-password#workspace=northwind&token=one-time-secret");
  const replaceSpy = vi.spyOn(window.history, "replaceState");
  const calls = mockApi({ "POST /auth/link": {} });

  render(
    <MemoryRouter initialEntries={["/set-password"]}>
      <App />
    </MemoryRouter>,
  );

  expect(await screen.findByRole("heading", { name: "Set your password" })).toBeInTheDocument();
  expect(window.location.hash).toBe("");
  expect(replaceSpy).toHaveBeenCalled();

  fireEvent.change(screen.getByLabelText("New password (12 or more)"), { target: { value: "long-enough-pw" } });
  fireEvent.change(screen.getByLabelText("Repeat new password"), { target: { value: "different-pw1" } });
  fireEvent.click(screen.getByRole("button", { name: "Set password" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("The two new passwords differ.");
  expect(calls).toHaveLength(0);

  fireEvent.change(screen.getByLabelText("Repeat new password"), { target: { value: "long-enough-pw" } });
  fireEvent.click(screen.getByRole("button", { name: "Set password" }));

  const link = await screen.findByRole("link", { name: "Sign in" });
  expect(link).toHaveAttribute("href", "/");
  await waitFor(() =>
    expect(calls.find((call) => call.route === "POST /auth/link")?.body).toEqual({
      tenant_slug: "northwind",
      token: "one-time-secret",
      new_password: "long-enough-pw",
    }),
  );
  expect(calls.some((call) => call.route === "GET /auth/me")).toBe(false);
});

test("without a token it says the link is incomplete", async () => {
  window.history.replaceState(null, "", "/set-password");
  mockApi({});

  render(
    <MemoryRouter initialEntries={["/set-password"]}>
      <App />
    </MemoryRouter>,
  );

  expect(await screen.findByText(/link is incomplete/i)).toBeInTheDocument();
  expect(screen.queryByLabelText("New password (12 or more)")).toBeNull();
});
