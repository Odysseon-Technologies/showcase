import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, test, vi } from "vitest";

import App from "./App";
import { DataTable, EmptyState } from "./components/ui";
import type { Column } from "./components/ui";

const NAV_LABELS = [
  "Overview",
  "Import",
  "Forecasts",
  "Inventory",
  "Stock health",
  "Planner",
  "Scenarios",
  "Approvals",
  "Evaluation",
  "Settings",
] as const;

const ME = {
  user_id: 1,
  tenant_id: 1,
  tenant_slug: "northwind",
  role: "planner",
  email: "a@b.co",
  second_factor: false,
  second_factor_missing: false,
};

function reply(status: number, body: unknown) {
  return new Response(status === 204 ? null : JSON.stringify(body), { status });
}

let signedIn = true;
beforeEach(() => {
  signedIn = true;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      if (url.endsWith("/auth/login")) {
        signedIn = true;
        return reply(200, { status: "signed_in", tenant: ME.tenant_slug, role: ME.role });
      }
      if (url.endsWith("/auth/logout")) {
        signedIn = false;
        return reply(204, null);
      }
      if (url.endsWith("/auth/me")) return signedIn ? reply(200, ME) : reply(401, { detail: "Missing authentication token" });
      return reply(404, { detail: "Not found" });
    }),
  );
});

async function renderApp(initialEntries: string[] = ["/"]) {
  render(
    <MemoryRouter initialEntries={initialEntries}>
      <App />
    </MemoryRouter>,
  );
  if (signedIn) await screen.findByRole("navigation", { name: "ATLAS sections" });
}

describe("session", () => {
  test("signed out shows only the sign-in form, and signing in opens the workspace", async () => {
    signedIn = false;
    const stored = vi.spyOn(Storage.prototype, "setItem");
    await renderApp();
    await screen.findByRole("heading", { name: "Sign in to ATLAS" });
    expect(screen.queryByRole("navigation")).toBeNull();
    fireEvent.change(screen.getByLabelText("Workspace"), { target: { value: "northwind" } });
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "a@b.co" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "correct-horse" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("northwind")).toBeInTheDocument();
    expect(stored).not.toHaveBeenCalled(); // the session lives in the HttpOnly cookie only
  });

  test("signing out returns to the sign-in form", async () => {
    await renderApp();
    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    expect(await screen.findByRole("heading", { name: "Sign in to ATLAS" })).toBeInTheDocument();
  });

  test("code step in sign-in keeps details, shows hint and Back, and rejects wrong code", async () => {
    signedIn = false;
    const logins: unknown[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        if (url.endsWith("/auth/login")) {
          const payload = JSON.parse(String(init?.body ?? "{}")) as { code?: string };
          logins.push(payload);
          if (!payload.code) return reply(200, { status: "code_required", tenant: null, role: null });
          if (payload.code !== "123456") return reply(401, { detail: "Invalid code" });
          signedIn = true;
          return reply(200, { status: "signed_in", tenant: ME.tenant_slug, role: ME.role });
        }
        if (url.endsWith("/auth/me")) return signedIn ? reply(200, ME) : reply(401, { detail: "Missing authentication token" });
        return reply(404, { detail: "Not found" });
      }),
    );

    await renderApp();
    await screen.findByRole("heading", { name: "Sign in to ATLAS" });
    fireEvent.change(screen.getByLabelText("Workspace"), { target: { value: "northwind" } });
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "a@b.co" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "correct-horse" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));

    const codeInput = await screen.findByLabelText(/Code from your authenticator app/);
    expect(codeInput).toHaveAttribute("autocomplete", "one-time-code");
    expect(screen.getByText(/recovery code works too/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Back" })).toBeInTheDocument();
    expect(screen.queryByLabelText("Workspace")).toBeNull();

    fireEvent.change(codeInput, { target: { value: "000000" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("That code is not right.");

    fireEvent.change(screen.getByLabelText(/Code from your authenticator app/), { target: { value: "123456" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("navigation", { name: "ATLAS sections" })).toBeInTheDocument();
    expect(logins).toEqual([
      { email: "a@b.co", password: "correct-horse", tenant_slug: "northwind" },
      { email: "a@b.co", password: "correct-horse", tenant_slug: "northwind", code: "000000" },
      { email: "a@b.co", password: "correct-horse", tenant_slug: "northwind", code: "123456" },
    ]);
  });

  test("setup screen gate hides the app until two-step sign-in is set up", async () => {
    let missing = true;
    const requested: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        requested.push(url);
        if (url.endsWith("/auth/me")) return reply(200, { ...ME, second_factor: !missing, second_factor_missing: missing });
        if (url.endsWith("/auth/second-factor/start")) return reply(200, { secret: "JBSWY3DPEHPK3PXP", qr: "data:image/svg+xml,<svg/>" });
        if (url.endsWith("/auth/second-factor/confirm")) {
          missing = false;
          return reply(200, { recovery_codes: ["AAAA-BBBB-CCCC-DDDD"] });
        }
        return reply(404, { detail: "Not found" });
      }),
    );

    render(
      <MemoryRouter initialEntries={["/"]}>
        <App />
      </MemoryRouter>,
    );

    expect(await screen.findByRole("heading", { name: "Set up two-step sign-in" })).toBeInTheDocument();
    expect(screen.getByText(/requires two-step sign-in before you can open ATLAS/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign out" })).toBeInTheDocument();
    expect(screen.queryByRole("navigation")).toBeNull();
    expect(requested.every((url) => url.includes("/auth/"))).toBe(true);

    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "correct-horse" } });
    fireEvent.click(screen.getByRole("button", { name: "Set up two-step sign-in" }));
    fireEvent.change(await screen.findByLabelText(/Code from your authenticator app/), { target: { value: "123456" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));

    expect(await screen.findByText("AAAA-BBBB-CCCC-DDDD")).toBeInTheDocument();
    expect(screen.queryByRole("navigation")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "I have saved them" }));
    expect(await screen.findByRole("navigation", { name: "ATLAS sections" })).toBeInTheDocument();
  });
});

describe("App shell", () => {
  test("renders all ten navigation links", async () => {
    await renderApp();
    const nav = screen.getByRole("navigation", { name: "ATLAS sections" });
    for (const label of NAV_LABELS) {
      expect(label).toBeTruthy();
      expect(nav).toContainElement(screen.getByRole("link", { name: label }));
    }
    expect(nav.querySelectorAll("a")).toHaveLength(NAV_LABELS.length);
    expect([...nav.querySelectorAll(".rail-group")].map((item) => item.textContent)).toEqual(["Data", "Plan", "Check"]);
  });

  test("redirects the index route to Overview", async () => {
    await renderApp();
    expect(await screen.findByRole("heading", { name: "Overview", level: 1 })).toBeInTheDocument();
  });

  test("clicking Planner shows its heading and marks the link current", async () => {
    await renderApp();
    const plannerLink = screen.getByRole("link", { name: "Planner" });
    fireEvent.click(plannerLink);

    expect(
      screen.getByRole("heading", { name: "Replenishment Planner", level: 1 }),
    ).toBeInTheDocument();
    expect(plannerLink).toHaveAttribute("aria-current", "page");
  });

  test("a new page names itself in the tab and takes the focus, and the theme can be changed", async () => {
    await renderApp();
    fireEvent.click(screen.getByRole("link", { name: "Settings" }));
    expect(document.title).toBe("Settings · ATLAS");
    expect(screen.getByRole("heading", { name: "Settings", level: 1 })).toHaveFocus();
    fireEvent.click(screen.getByRole("button", { name: "Dark theme" }));
    expect(document.documentElement.dataset.theme).toBe("dark");
    fireEvent.click(screen.getByRole("button", { name: "Light theme" }));
    expect(document.documentElement.dataset.theme).toBe("light");
  });

  test("renders a not-found state for unknown routes", async () => {
    await renderApp(["/nope"]);
    expect(screen.getByRole("heading", { name: "Page not found" })).toBeInTheDocument();
  });
});

describe("EmptyState", () => {
  test("renders title and description", () => {
    render(
      <EmptyState
        title="No data yet — import a dataset to begin"
        description="Nothing imported."
      />,
    );
    expect(screen.getByRole("status")).toBeInTheDocument();
    expect(screen.getByText("Nothing imported.")).toBeInTheDocument();
  });
});

describe("DataTable", () => {
  interface Row {
    sku: string;
    qty: number;
  }

  const columns: Column<Row>[] = [
    { key: "sku", header: "SKU" },
    {
      key: "qty",
      header: "On hand",
      align: "right",
      format: (value) => new Intl.NumberFormat("en-US").format(value),
    },
  ];

  test("renders the empty state when there are no rows", () => {
    render(<DataTable columns={columns} data={[]} label="Inventory" />);
    expect(
      screen.getByRole("heading", {
        name: "No data yet — import a dataset to begin",
      }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("table")).toBeNull();
  });

  test("renders formatted numbers right-aligned", () => {
    render(<DataTable columns={columns} data={[{ sku: "SKU-1", qty: 1234 }]} />);
    const cell = screen.getByText("1,234");
    expect(cell).toHaveClass("num");
    expect(cell.closest("th")).toBeNull();
    expect(screen.getByRole("columnheader", { name: "On hand" })).toHaveClass(
      "num",
    );
  });

  test("formats numbers by default when no formatter is supplied", () => {
    const plain: Column<Row>[] = [{ key: "qty", header: "On hand", align: "right" }];
    render(<DataTable columns={plain} data={[{ sku: "SKU-1", qty: 9876.5 }]} />);
    expect(screen.getByText("9,876.5")).toBeInTheDocument();
  });
});
