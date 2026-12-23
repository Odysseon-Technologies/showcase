"""Run a read-only load test against a local ATLAS server using one shared session.

Example (PowerShell or bash, with ATLAS_DEMO_PASSWORD set in the environment):
    uv run python scripts/load_test.py --workspace northwind-distribution --email planner@northwind-distribution.demo
"""

from __future__ import annotations

import argparse
import asyncio
import math
import os
import random
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

import httpx

LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1"})
MAX_ERROR_RATE = 0.001
INVENTORY_PAGE_SIZE = 50
SKU_LIMIT = 500
FORECAST_LIST_LIMITS = (20, 200)
HEALTH_WINDOWS = (60, 90, 180, 365)
HEALTH_COVERS = (60, 90, 180, 365)
HISTORY_DAYS = (60, 120, 365)
Params = dict[str, str | int]


@dataclass(frozen=True, slots=True)
class Route:
    name: str
    choose: Callable[[random.Random], tuple[str, Params | None]]


@dataclass(slots=True)
class RouteStats:
    latencies_ms: list[float] = field(default_factory=list)
    errors: int = 0


def _json_or_none(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return None


def _fixed(path: str, params: Params | None = None) -> Route:
    return Route(f"GET /{path}", lambda _rng: (path, params))


def _with_location(path: str, location_ids: list[int]) -> Route:
    choices: list[int | None] = [None, *location_ids]

    def pick(rng: random.Random) -> tuple[str, Params | None]:
        location_id = rng.choice(choices)
        return path, {"location_id": location_id} if location_id is not None else None

    return Route(f"GET /{path}", pick)


def _inventory(location_ids: list[int], total: int) -> Route:
    choices: list[int | None] = [None, *location_ids]
    max_offset = max(0, ((total - 1) // INVENTORY_PAGE_SIZE) * INVENTORY_PAGE_SIZE) if total > 0 else 0
    offsets = list(range(0, max_offset + 1, INVENTORY_PAGE_SIZE)) or [0]

    def pick(rng: random.Random) -> tuple[str, Params]:
        location_id = rng.choice(choices)
        params: Params = {
            "limit": INVENTORY_PAGE_SIZE,
            "offset": rng.choice(offsets) if location_id is None else 0,
        }
        if location_id is not None:
            params["location_id"] = location_id
        return "api/v1/inventory", params

    return Route("GET /api/v1/inventory", pick)


def _stock_health(location_ids: list[int]) -> Route:
    choices: list[int | None] = [None, *location_ids]

    def pick(rng: random.Random) -> tuple[str, Params]:
        params: Params = {
            "days": rng.choice(HEALTH_WINDOWS),
            "max_cover_days": rng.choice(HEALTH_COVERS),
        }
        location_id = rng.choice(choices)
        if location_id is not None:
            params["location_id"] = location_id
        return "api/v1/operations/stock-health", params

    return Route("GET /api/v1/operations/stock-health", pick)


def _forecast_runs() -> Route:
    return Route(
        "GET /api/v1/forecast-runs",
        lambda rng: ("api/v1/forecast-runs", {"limit": rng.choice(FORECAST_LIST_LIMITS)}),
    )


def _by_id(template: str, ids: list[int]) -> Route:
    def pick(rng: random.Random) -> tuple[str, None]:
        return template.format(id=rng.choice(ids)), None

    return Route(f"GET /{template.replace('{id}', '{run_id}')}", pick)


def _series(targets: list[tuple[int, int, int]]) -> Route:
    def pick(rng: random.Random) -> tuple[str, Params]:
        run_id, sku_id, location_id = rng.choice(targets)
        return (
            f"api/v1/forecast-runs/{run_id}/series",
            {"sku_id": sku_id, "location_id": location_id, "history_days": rng.choice(HISTORY_DAYS)},
        )

    return Route("GET /api/v1/forecast-runs/{run_id}/series", pick)


def _projection(targets: list[tuple[int, int]]) -> Route:
    def pick(rng: random.Random) -> tuple[str, None]:
        plan_id, line_id = rng.choice(targets)
        return f"api/v1/recommendation-runs/{plan_id}/lines/{line_id}/projection", None

    return Route("GET /api/v1/recommendation-runs/{run_id}/lines/{line_id}/projection", pick)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Load test the read routes a planner's browser uses in ATLAS.")
    parser.add_argument("--url", default="http://127.0.0.1:8010", help="Base URL of the ATLAS server.")
    parser.add_argument("--workspace", required=True, help="Workspace slug to sign into.")
    parser.add_argument("--email", required=True, help="Account email to sign into.")
    parser.add_argument("--users", type=int, default=50, help="Number of simulated concurrent people.")
    parser.add_argument("--seconds", type=float, default=60.0, help="Duration of the test in seconds.")
    parser.add_argument("--think", type=float, default=1.0, help="Average pause between requests per person, in seconds.")
    parser.add_argument("--max-p95", type=float, default=1500.0, help="Fail if any route's p95 exceeds this many ms.")
    parser.add_argument(
        "--i-own-this-server",
        action="store_true",
        help="Allow running against a host other than localhost or 127.0.0.1.",
    )
    return parser.parse_args()


def _validate_target(args: argparse.Namespace) -> str:
    parsed = urlsplit(args.url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        sys.exit(f"Invalid --url: {args.url}")
    if parsed.hostname.lower() not in LOCAL_HOSTS and not args.i_own_this_server:
        sys.exit(
            f"Refused: '{parsed.hostname}' is not localhost or 127.0.0.1. "
            "Pass --i-own-this-server if you are allowed to load test it."
        )
    if args.users < 1:
        sys.exit("--users must be at least 1.")
    if args.seconds <= 0:
        sys.exit("--seconds must be greater than 0.")
    if args.think < 0:
        sys.exit("--think cannot be negative.")
    if args.max_p95 <= 0:
        sys.exit("--max-p95 must be greater than 0.")
    return args.url.rstrip("/") + "/"


async def _sign_in(client: httpx.AsyncClient, workspace: str, email: str, password: str) -> None:
    try:
        response = await client.post(
            "api/v1/auth/login",
            json={"email": email, "password": password, "tenant_slug": workspace},
        )
    except httpx.TransportError as error:
        sys.exit(f"Could not reach the server to sign in: {error}")
    payload = _json_or_none(response)
    if response.status_code != 200:
        detail = ""
        if isinstance(payload, dict) and isinstance(payload.get("detail"), str):
            detail = f": {payload['detail']}"
        sys.exit(f"Sign-in failed (HTTP {response.status_code}){detail}")
    if isinstance(payload, dict) and payload.get("status") == "code_required":
        sys.exit("Sign-in requires a second-factor code, which this script cannot enter.")


async def _get_json(client: httpx.AsyncClient, path: str, params: Params | None = None) -> tuple[int, Any]:
    try:
        response = await client.get(path, params=params)
    except httpx.TransportError as error:
        print(f"Discovery failed for /{path}: {error}")
        return 0, None
    return response.status_code, _json_or_none(response) if response.status_code == 200 else None


async def _build_routes(client: httpx.AsyncClient) -> list[Route]:
    notes: list[str] = []

    _, loc_data = await _get_json(client, "api/v1/locations")
    location_ids = [
        item["id"]
        for item in (loc_data.get("items", []) if isinstance(loc_data, dict) else [])
        if isinstance(item, dict) and isinstance(item.get("id"), int)
    ]

    _, inv_data = await _get_json(client, "api/v1/inventory", {"limit": INVENTORY_PAGE_SIZE, "offset": 0})
    inv_total = inv_data.get("total", 0) if isinstance(inv_data, dict) and isinstance(inv_data.get("total"), int) else 0

    _, forecast_data = await _get_json(client, "api/v1/forecast-runs", {"limit": 20})
    forecast_run_ids = [
        run["id"]
        for run in (forecast_data if isinstance(forecast_data, list) else [])
        if isinstance(run, dict) and run.get("status") == "succeeded" and isinstance(run.get("id"), int)
    ]

    series_targets: list[tuple[int, int, int]] = []
    if forecast_run_ids:
        run_id = forecast_run_ids[0]
        _, eval_data = await _get_json(client, f"api/v1/forecast-runs/{run_id}/evaluation")
        for row in eval_data.get("series", []) if isinstance(eval_data, dict) else []:
            if (
                isinstance(row, dict)
                and isinstance(row.get("sku_id"), int)
                and isinstance(row.get("location_id"), int)
            ):
                series_targets.append((run_id, row["sku_id"], row["location_id"]))

    _, plan_data = await _get_json(client, "api/v1/recommendation-runs", {"limit": 20})
    plan_ids = [
        plan["id"]
        for plan in (plan_data if isinstance(plan_data, list) else [])
        if isinstance(plan, dict) and isinstance(plan.get("id"), int)
    ]

    projection_targets: list[tuple[int, int]] = []
    budget_curve_ids: list[int] = []
    if plan_ids:
        plan_id = plan_ids[0]
        _, lines_data = await _get_json(client, f"api/v1/recommendation-runs/{plan_id}/lines")
        for line in lines_data if isinstance(lines_data, list) else []:
            if (
                isinstance(line, dict)
                and line.get("status") != "withheld"
                and isinstance(line.get("id"), int)
            ):
                projection_targets.append((plan_id, line["id"]))

        # Warm the server's budget-curve cache once so parallel users do not hit the single-slot 503 guard.
        curve_status, _ = await _get_json(client, f"api/v1/recommendation-runs/{plan_id}/budget-curve")
        if curve_status == 200:
            budget_curve_ids.append(plan_id)
        else:
            notes.append(f"Skipped budget-curve route (discovery returned HTTP {curve_status}).")

    routes: list[Route] = [
        _fixed("api/v1/auth/me"),
        _fixed("api/v1/locations"),
        _fixed("api/v1/skus", {"limit": SKU_LIMIT}),
        _inventory(location_ids, inv_total),
        _with_location("api/v1/operations/summary", location_ids),
        _stock_health(location_ids),
        _forecast_runs(),
        _fixed("api/v1/recommendation-runs", {"limit": 20}),
        _fixed("api/v1/settings"),
    ]
    if forecast_run_ids:
        routes.append(_by_id("api/v1/forecast-runs/{id}/evaluation", forecast_run_ids))
    else:
        notes.append("Skipped forecast evaluation route (no finished forecast run found).")
    if series_targets:
        routes.append(_series(series_targets))
    else:
        notes.append("Skipped forecast series route (no SKU and location pairs found).")
    if plan_ids:
        routes.append(_by_id("api/v1/recommendation-runs/{id}", plan_ids))
        routes.append(_by_id("api/v1/recommendation-runs/{id}/lines", plan_ids))
        routes.append(_by_id("api/v1/recommendation-runs/{id}/history", plan_ids))
    else:
        notes.append("Skipped plan detail routes (no plan found).")
    if projection_targets:
        routes.append(_projection(projection_targets))
    else:
        notes.append("Skipped line projection route (no non-withheld plan line found).")
    if budget_curve_ids:
        routes.append(_by_id("api/v1/recommendation-runs/{id}/budget-curve", budget_curve_ids))

    for note in notes:
        print(f"Note: {note}")
    return routes


async def _run_user(
    client: httpx.AsyncClient,
    routes: list[Route],
    stats: dict[str, RouteStats],
    deadline: float,
    think: float,
    seed: int,
) -> None:
    rng = random.Random(seed)
    remaining = deadline - time.monotonic()
    if think > 0 and remaining > 0:
        await asyncio.sleep(rng.uniform(0.0, min(think, 1.0, remaining * 0.5)))

    while time.monotonic() < deadline:
        route = rng.choice(routes)
        path, params = route.choose(rng)
        bucket = stats[route.name]
        started = time.perf_counter()
        try:
            response = await client.get(path, params=params)
        except httpx.TransportError:
            bucket.latencies_ms.append((time.perf_counter() - started) * 1000.0)
            bucket.errors += 1
        else:
            bucket.latencies_ms.append((time.perf_counter() - started) * 1000.0)
            if response.status_code >= 400:
                bucket.errors += 1
        if think > 0:
            pause = min(deadline - time.monotonic(), rng.expovariate(1.0 / think))
            if pause <= 0:
                break
            await asyncio.sleep(pause)


def _percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil(pct / 100.0 * len(ordered)) - 1))
    return ordered[index]


def _print_report(stats: dict[str, RouteStats], elapsed: float, max_p95: float) -> int:
    name_width = max(len("Route"), *(len(name) for name in stats))
    header = f"{'Route':<{name_width}}  {'Requests':>8}  {'Errors':>6}  {'p50 ms':>8}  {'p95 ms':>8}  {'max ms':>8}"
    print(header)
    print("-" * len(header))

    total_requests = 0
    total_errors = 0
    slow_routes: list[str] = []

    for name in sorted(stats):
        bucket = stats[name]
        count = len(bucket.latencies_ms)
        total_requests += count
        total_errors += bucket.errors
        if count == 0:
            print(f"{name:<{name_width}}  {0:>8}  {0:>6}  {'n/a':>8}  {'n/a':>8}  {'n/a':>8}")
            continue
        p50 = _percentile(bucket.latencies_ms, 50)
        p95 = _percentile(bucket.latencies_ms, 95)
        peak = max(bucket.latencies_ms)
        if p95 > max_p95:
            slow_routes.append(f"{name} ({p95:.1f} ms)")
        print(f"{name:<{name_width}}  {count:>8}  {bucket.errors:>6}  {p50:>8.1f}  {p95:>8.1f}  {peak:>8.1f}")

    if total_requests == 0:
        print("No requests finished.")
        return 1

    rps = total_requests / elapsed if elapsed > 0 else 0.0
    error_rate = total_errors / total_requests
    print()
    print(
        f"Total: {total_requests} requests in {elapsed:.1f} s ({rps:.1f} req/s), "
        f"{total_errors} errors ({error_rate:.2%})."
    )

    failures: list[str] = []
    if error_rate > MAX_ERROR_RATE:
        failures.append(f"error rate {error_rate:.2%} exceeds {MAX_ERROR_RATE:.1%}")
    if slow_routes:
        failures.append(f"p95 above {max_p95:.0f} ms on: {', '.join(slow_routes)}")
    if failures:
        print("FAIL: " + "; ".join(failures))
        return 1
    print(f"PASS: error rate <= {MAX_ERROR_RATE:.1%} and all routes p95 <= {max_p95:.0f} ms.")
    return 0


async def _run(args: argparse.Namespace) -> int:
    base_url = _validate_target(args)
    password = os.environ.get("ATLAS_DEMO_PASSWORD", "")
    if not password:
        sys.exit("Set ATLAS_DEMO_PASSWORD before running the load test.")

    limits = httpx.Limits(max_connections=max(args.users, 100), max_keepalive_connections=max(args.users, 50))
    timeout = httpx.Timeout(30.0)
    async with httpx.AsyncClient(base_url=base_url, limits=limits, timeout=timeout) as client:
        await _sign_in(client, args.workspace, args.email, password)
        routes = await _build_routes(client)
        stats = {route.name: RouteStats() for route in routes}
        print(f"Running {args.users} users for {args.seconds:.1f} s (average pause {args.think:.2f} s) against {base_url}")
        started = time.monotonic()
        deadline = started + args.seconds
        await asyncio.gather(*(_run_user(client, routes, stats, deadline, args.think, seed) for seed in range(args.users)))
        elapsed = time.monotonic() - started
    return _print_report(stats, elapsed, args.max_p95)


def main() -> None:
    raise SystemExit(asyncio.run(_run(_parse_args())))


if __name__ == "__main__":
    main()
