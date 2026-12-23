import { act, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { SeriesChart } from "../components/SeriesChart";
import { formatDate, formatMoney, formatPercent, formatQty } from "../format";
import { useApi } from "../hooks/useApi";
import { UNAUTHORIZED_EVENT, apiGet, apiPath, apiPost } from "./client";

const stub = (status: number, body: unknown) => {
  const fetch = vi.fn(async (_url: string, _init?: RequestInit) => new Response(JSON.stringify(body), { status }));
  vi.stubGlobal("fetch", fetch);
  return fetch;
};

afterEach(() => vi.unstubAllGlobals());

describe("client", () => {
  test("builds paths and drops empty filters", () => {
    expect(apiPath("/skus", { q: "a b", offset: 0, category: "", location: null })).toBe("/api/v1/skus?q=a+b&offset=0");
  });

  test("sends same-origin credentials and a JSON body", async () => {
    const fetch = stub(200, { id: 1 });
    await expect(apiPost("/scenarios", { budget: "100" })).resolves.toEqual({ id: 1 });
    expect(fetch.mock.calls[0][1]).toMatchObject({ method: "POST", credentials: "same-origin", body: '{"budget":"100"}' });
  });

  test("turns error details into messages", async () => {
    stub(409, { detail: "Already approved" });
    await expect(apiGet("/x")).rejects.toMatchObject({ status: 409, message: "Already approved" });
    stub(422, { detail: [{ loc: ["body", "horizon"], msg: "must be 14 or 28" }] });
    await expect(apiGet("/x")).rejects.toMatchObject({ message: "horizon: must be 14 or 28" });
  });

  test("announces an expired session", async () => {
    stub(401, { detail: "expired" });
    const heard = vi.fn();
    window.addEventListener(UNAUTHORIZED_EVENT, heard);
    await expect(apiGet("/x")).rejects.toMatchObject({ status: 401 });
    window.removeEventListener(UNAUTHORIZED_EVENT, heard);
    expect(heard).toHaveBeenCalledOnce();
  });

  test("reports an unreachable server", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("failed")));
    await expect(apiGet("/x")).rejects.toMatchObject({ status: 0 });
  });
});

describe("useApi", () => {
  test("loads, then reloads", async () => {
    const fetch = stub(200, { total: 3 });
    const { result } = renderHook(() => useApi<{ total: number }>("/skus"));
    expect(result.current).toMatchObject({ loading: true, data: null });
    await waitFor(() => expect(result.current).toMatchObject({ loading: false, data: { total: 3 } }));
    act(() => result.current.reload());
    await waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));
  });

  test("never shows one path's data under another path", async () => {
    stub(200, { id: "first" });
    const { result, rerender } = renderHook(({ path }) => useApi<{ id: string }>(path), { initialProps: { path: "/a" } });
    await waitFor(() => expect(result.current.data).toEqual({ id: "first" }));
    rerender({ path: "/b" });
    expect(result.current).toMatchObject({ loading: true, data: null });
    await waitFor(() => expect(result.current.loading).toBe(false));
  });

  test("a null path loads nothing", () => {
    const fetch = stub(200, {});
    const { result } = renderHook(() => useApi(null));
    expect(result.current.loading).toBe(false);
    expect(fetch).not.toHaveBeenCalled();
  });
});

describe("format", () => {
  test("missing figures read N/A, never zero", () => {
    for (const text of [formatQty(null), formatMoney(null, "INR"), formatMoney("5", null), formatPercent(undefined), formatDate("")]) {
      expect(text).toBe("N/A");
    }
    expect(formatQty(0)).toBe("0");
  });

  test("reads exact decimals and dates", () => {
    expect(formatMoney("672.0000", "INR").replace(/\s/g, " ")).toBe("INR 672.00");
    expect(formatPercent("0.153")).toBe("15.3%");
    expect(formatDate("2026-12-01")).toBe("01 Dec 2026");
  });
});

describe("SeriesChart", () => {
  const dates = ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"];

  test("a missing day breaks the line and no band is drawn unless given", () => {
    const { container } = render(
      <SeriesChart title="Demand" unit="units per day" dates={dates} series={[{ name: "Actual", tone: "actual", values: [4, null, 6, 8] }]} />,
    );
    expect(container.querySelectorAll(".line")).toHaveLength(1);
    expect(container.querySelectorAll(".dot")).toHaveLength(1);
    expect(container.querySelector(".band")).toBeNull();
    expect(screen.getAllByRole("cell", { hidden: true }).map((c) => c.textContent)).toContain("N/A");
  });

  test("arrow keys read out values and the interval", () => {
    render(
      <SeriesChart
        title="Demand"
        unit="units per day"
        dates={dates}
        series={[{ name: "Forecast", tone: "primary", values: [4, 5, 6, 8] }]}
        band={{ name: "P10 to P90", lower: [2, 3, 4, 5], upper: [6, 7, 8, 11] }}
      />,
    );
    fireEvent.keyDown(screen.getByRole("img"), { key: "ArrowRight" });
    expect(screen.getByRole("status")).toHaveTextContent("01 Dec 2026");
    expect(screen.getByRole("status")).toHaveTextContent("2 to 6");
  });
});
