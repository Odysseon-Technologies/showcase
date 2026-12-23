import { render } from "@testing-library/react";
import type { ReactElement, ReactNode } from "react";
import { MemoryRouter } from "react-router-dom";
import { vi } from "vitest";

import type { Role } from "../api/types";
import { AuthProvider, useAuth } from "../auth";

export interface MockCall {
  /** "GET /inventory", without /api/v1 and without the query. */
  route: string;
  query: Record<string, string>;
  body: unknown;
}

class Failure {
  constructor(
    readonly status: number,
    readonly detail: string,
  ) {}
}

/** Use as a route value to make the API answer with an error. */
export function fail(status: number, detail: string): Failure {
  return new Failure(status, detail);
}

/**
 * Answer API calls in a test. Keys are "METHOD /path" without /api/v1 or a query; a value is the JSON body,
 * fail(status, message), or a function of the call that returns either. Unknown routes answer 404.
 * Returns the list of calls made so far; it grows as the page works.
 */
export function mockApi(routes: Record<string, unknown>): MockCall[] {
  const calls: MockCall[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: string, init?: RequestInit) => {
      const url = new URL(input, "http://localhost");
      const call: MockCall = {
        route: `${init?.method ?? "GET"} ${url.pathname.replace(/^\/api\/v1/, "")}`,
        query: Object.fromEntries(url.searchParams),
        body: typeof init?.body === "string" ? JSON.parse(init.body) : (init?.body ?? null),
      };
      if (call.route !== "GET /auth/me") calls.push(call);
      const route = routes[call.route] ?? fail(404, `No mock for ${call.route}`);
      const answer: unknown = typeof route === "function" ? route(call) : route;
      return answer instanceof Failure
        ? new Response(JSON.stringify({ detail: answer.detail }), { status: answer.status })
        : new Response(JSON.stringify(answer), { status: 200 });
    }),
  );
  return calls;
}

function SignedIn({ children }: { children: ReactNode }) {
  return useAuth().me ? children : null;
}

/** Render a page as the app does: inside a router, with a signed-in user of the given role (user id 1). Call after mockApi. */
export function renderPage(
  page: ReactElement,
  { role = "planner", path = "/", secondFactor = false }: { role?: Role; path?: string; secondFactor?: boolean } = {},
) {
  const answer = globalThis.fetch;
  vi.stubGlobal("fetch", async (input: string, init?: RequestInit) => {
    if (input.endsWith("/auth/me")) {
      if (vi.isMockFunction(answer)) {
        const res = await answer(input, init);
        if (res.status !== 404) return res;
      }
      return new Response(
        JSON.stringify({
          user_id: 1,
          tenant_id: 1,
          tenant_slug: "demo",
          role,
          email: "user@demo.test",
          second_factor: secondFactor,
          second_factor_missing: false,
        }),
        { status: 200 },
      );
    }
    return answer(input, init);
  });
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <SignedIn>{page}</SignedIn>
      </AuthProvider>
    </MemoryRouter>,
  );
}
