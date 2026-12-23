import { fireEvent, screen, waitFor } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import { mockApi, renderPage } from "../test/mockApi";
import { SecondFactor } from "./SecondFactor";

test("sets up two-step sign-in, shows QR, secret and recovery codes once, then turns it off", async () => {
  let secondFactor = false;
  const writeText = vi.fn(async () => undefined);
  Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });

  const calls = mockApi({
    "GET /auth/me": () => ({
      user_id: 1,
      tenant_id: 1,
      tenant_slug: "demo",
      role: "planner",
      email: "planner@demo.test",
      second_factor: secondFactor,
      second_factor_missing: false,
    }),
    "POST /auth/second-factor/start": {
      secret: "JBSWY3DPEHPK3PXP",
      qr: "data:image/svg+xml;utf8,<svg></svg>",
    },
    "POST /auth/second-factor/confirm": () => {
      secondFactor = true;
      return { recovery_codes: ["1111-2222-3333-4444", "5555-6666-7777-8888"] };
    },
    "POST /auth/second-factor/off": () => {
      secondFactor = false;
      return {};
    },
  });

  renderPage(<SecondFactor />);
  fireEvent.change(await screen.findByLabelText("Password"), { target: { value: "my-password-12" } });
  fireEvent.click(screen.getByRole("button", { name: "Set up two-step sign-in" }));

  const qr = await screen.findByAltText("QR code for your authenticator app");
  expect(qr).toHaveAttribute("src", "data:image/svg+xml;utf8,<svg></svg>");
  expect(screen.getByText("JBSWY3DPEHPK3PXP")).toBeInTheDocument();

  fireEvent.change(screen.getByLabelText("Code from your authenticator app"), { target: { value: "654321" } });
  fireEvent.click(screen.getByRole("button", { name: "Confirm" }));

  expect(await screen.findByText("1111-2222-3333-4444")).toBeInTheDocument();
  expect(screen.getByText("5555-6666-7777-8888")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Copy" }));
  await waitFor(() => expect(writeText).toHaveBeenCalledWith("1111-2222-3333-4444\n5555-6666-7777-8888"));

  fireEvent.click(screen.getByRole("button", { name: "I have saved them" }));
  expect(await screen.findByRole("button", { name: "Turn off two-step sign-in" })).toBeInTheDocument();

  fireEvent.change(screen.getByLabelText("Password"), { target: { value: "my-password-12" } });
  fireEvent.change(screen.getByLabelText(/Code from your authenticator app/), { target: { value: "1111-2222-3333-4444" } });
  fireEvent.click(screen.getByRole("button", { name: "Turn off two-step sign-in" }));

  expect(await screen.findByRole("button", { name: "Set up two-step sign-in" })).toBeInTheDocument();
  expect(calls.find((call) => call.route === "POST /auth/second-factor/off")?.body).toEqual({
    password: "my-password-12",
    code: "1111-2222-3333-4444",
  });
});
