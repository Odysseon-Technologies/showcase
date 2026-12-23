"""Deterministic synthetic supply-chain data for two fictional tenants.

Demand has learnable structure (level, trend, weekday, yearly pattern, promotions) and stock follows a simulated
reorder cycle, so stockouts censor sales for a reason. Unconstrained demand is written only to
ground_truth/latent_demand.csv and never appears in sales.csv. All values are invented.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np

Row = dict[str, Any]

# Last day of history, and the date of the inventory snapshot. Fixed, so the output depends on the arguments alone.
SNAPSHOT_DATE = date(2026, 11, 30)
SPARSE_SHARE = 0.25
DISRUPTED_SUPPLIER = "SUP-03"
DISRUPTION_DAYS = 45  # the disrupted supplier's lead time is raised for this many days before the snapshot


@dataclass(frozen=True)
class TenantConfig:
    name: str
    products: tuple[tuple[str, str], ...]  # (category, unit)
    locations: tuple[tuple[str, str], ...]  # (code, name)
    weekday: tuple[float, ...]  # demand multiplier, Monday first


TENANT_CONFIGS: dict[str, TenantConfig] = {
    "northwind-distribution": TenantConfig(
        "Northwind Distribution",
        (("Electronics", "unit"), ("Furniture", "unit"), ("Packaging", "unit"), ("Office Supplies", "unit")),
        (("WH-01", "Main Warehouse"), ("WH-02", "Regional Warehouse")),
        (1.25, 1.15, 1.1, 1.05, 1.1, 0.75, 0.6),
    ),
    "saffron-kitchens": TenantConfig(
        "Saffron Kitchens",
        (("Produce", "kg"), ("Dairy", "litre"), ("Dry Goods", "kg"), ("Beverages", "litre"), ("Bakery", "unit")),
        (("KT-01", "Central Kitchen"), ("KT-02", "Suburban Kitchen")),
        (0.8, 0.8, 0.9, 1.0, 1.2, 1.25, 1.05),
    ),
}


def _supplier_items(codes: list[str], rng: np.random.Generator) -> list[Row]:
    items = []
    for i, code in enumerate(codes):
        supplier = f"SUP-{i % 3 + 1:02d}"
        lead = int(rng.integers(2, 11))
        if supplier == DISRUPTED_SUPPLIER:
            lead = min(21, lead * 2 + 5)  # current terms include the disruption
        pack = int(rng.choice([1, 6, 10, 12, 24]))
        items.append({
            "supplier_code": supplier, "sku_code": code, "lead_time_days": lead,
            "min_order_qty": pack * int(rng.integers(0, 4)), "pack_qty": pack,
            "unit_cost": round(float(rng.uniform(15, 900)), 2), "currency": "INR",
        })
    return items


def _latent(days: list[date], weekday: tuple[float, ...], sparse: bool, promo: np.ndarray, rng: np.random.Generator) -> list[int]:
    n = len(days)
    if sparse:
        size = rng.uniform(2, 9)
        occurs = rng.random(n) < rng.uniform(0.12, 0.3)
        return [int(q) if hit else 0 for q, hit in zip(1 + rng.poisson(size, n), occurs)]
    level = rng.uniform(8, 60)
    t = np.arange(n)
    mean = level * (1 + rng.uniform(-0.1, 0.35) * t / max(n, 1))
    mean = mean * np.array([weekday[d.weekday()] for d in days])
    if n >= 365:
        phase = rng.uniform(0, 2 * math.pi)
        mean = mean * (1 + 0.2 * np.sin(2 * math.pi * np.array([d.timetuple().tm_yday for d in days]) / 365.25 + phase))
    mean = np.where(promo, mean * rng.uniform(1.3, 1.9), mean)
    return [int(q) for q in rng.poisson(mean * rng.lognormal(0, 0.1, n))]


def _simulate_stock(latent: list[int], item: Row, rng: np.random.Generator) -> tuple[list[int], int, list[tuple[int, int]]]:
    """Run a reorder-point policy. Returns sales per day, closing stock and open orders as (days until arrival, qty)."""
    n = len(latent)
    current_lead = item["lead_time_days"]
    disrupted = item["supplier_code"] == DISRUPTED_SUPPLIER
    usual_lead = max(2, (current_lead - 5) // 2) if disrupted else current_lead
    rate = max(sum(latent[:28]) / max(len(latent[:28]), 1), 0.2)
    stock = math.ceil(rate * (usual_lead + 10))
    pipeline: list[tuple[int, int]] = []  # (arrival day, qty)
    sales = []
    for day in range(n):
        stock += sum(q for arrival, q in pipeline if arrival == day)
        pipeline = [(a, q) for a, q in pipeline if a > day]
        sold = min(latent[day], stock)
        sales.append(sold)
        stock -= sold
        recent = sales[-28:]
        rate = max(sum(recent) / len(recent), 0.2)
        # A thin safety margin (0 to 4 days) makes stockouts occasional rather than impossible.
        if stock + sum(q for _, q in pipeline) <= rate * (usual_lead + rng.integers(0, 5)):
            want = max(rate * 14, item["min_order_qty"], 1)
            qty = math.ceil(want / item["pack_qty"]) * item["pack_qty"]
            lead = current_lead if disrupted and day >= n - DISRUPTION_DAYS else usual_lead
            pipeline.append((day + max(1, lead + int(rng.integers(-1, 3))), qty))
    return sales, stock, [(a - (n - 1), q) for a, q in pipeline]


def _generate_tenant(cfg: TenantConfig, days: int, skus: int, rng: np.random.Generator) -> dict[str, list[Row]]:
    dates = [SNAPSHOT_DATE - timedelta(days=days - 1 - i) for i in range(days)]
    codes = [f"SKU-{i + 1:03d}" for i in range(skus)]
    products = [cfg.products[i % len(cfg.products)] for i in range(skus)]
    items = _supplier_items(codes, rng)
    sparse = set(rng.choice(skus, size=max(1, math.ceil(SPARSE_SHARE * skus)), replace=False).tolist())
    # Demand and sales are keyed by (day, sku, location) first so the files come out ordered by date.
    sales: dict[tuple[int, int, int], Row] = {}
    latent_rows: dict[tuple[int, int, int], Row] = {}
    inventory: list[Row] = []
    orders: list[Row] = []

    for s, code in enumerate(codes):
        price = round(items[s]["unit_cost"] * float(rng.uniform(1.2, 1.6)), 2)
        promo = np.zeros(days, dtype=bool)
        if s not in sparse:
            for start in rng.integers(0, days, size=days // 60):  # week-long planned campaigns
                promo[start:start + 7] = True
        for l, (loc, _) in enumerate(cfg.locations):
            latent = _latent(dates, cfg.weekday, s in sparse, promo, rng)
            sold, stock, pipeline = _simulate_stock(latent, items[s], rng)
            for d in range(days):
                key = {"date": dates[d].isoformat(), "sku_code": code, "location_code": loc}
                sales[d, s, l] = {**key, "quantity_sold": sold[d], "stockout_flag": sold[d] < latent[d],
                                  "promotion": bool(promo[d]), "unit_price": price}
                latent_rows[d, s, l] = {**key, "quantity": latent[d]}
            inventory.append({"as_of": SNAPSHOT_DATE.isoformat(), "sku_code": code, "location_code": loc,
                              "on_hand": stock, "reserved": int(rng.integers(0, stock // 5 + 1))})
            if s == 0 and l == 0:
                # Always include one order that lands after stock runs out, so the shortage case is demonstrable.
                cover = math.ceil(stock / max(sum(sold[-28:]) / len(sold[-28:]), 0.2))
                pipeline = [(cover + 5, items[s]["pack_qty"] * 4)]
            for arrives_in, qty in pipeline:
                orders.append({"po_number": f"PO-{1001 + len(orders)}", "line_number": 1, "sku_code": code,
                               "location_code": loc, "qty_open": qty,
                               "expected_arrival": (SNAPSHOT_DATE + timedelta(days=arrives_in)).isoformat(),
                               "status": "open"})
    return {
        "skus.csv": [{"sku_code": c, "name": f"{cat} Item {i + 1}", "category": cat, "unit": unit}
                     for i, (c, (cat, unit)) in enumerate(zip(codes, products))],
        "locations.csv": [{"location_code": c, "name": n} for c, n in cfg.locations],
        "sales.csv": [sales[k] for k in sorted(sales)],
        "inventory.csv": inventory,
        "supplier_items.csv": items,
        "open_purchase_orders.csv": orders,
        "ground_truth/latent_demand.csv": [latent_rows[k] for k in sorted(latent_rows)],
    }


def generate(seed: int, days: int, skus: int) -> dict[str, dict[str, list[Row]]]:
    """Return {tenant slug: {file name: rows}}. The same arguments always give the same result."""
    if days < 1 or skus < 1:
        raise ValueError("days and skus must be at least 1")
    streams = np.random.default_rng(seed).spawn(len(TENANT_CONFIGS))
    return {slug: _generate_tenant(cfg, days, skus, rng) for (slug, cfg), rng in zip(TENANT_CONFIGS.items(), streams)}


def rows_to_csv(rows: list[Row]) -> str:
    if not rows:
        return ""
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def write_to_files(data: dict[str, dict[str, list[Row]]], output_dir: str | Path, seed: int, days: int, skus: int) -> dict[str, Any]:
    """Write every file plus manifest.json (seed, arguments, row counts, sha256) and return the manifest."""
    out = Path(output_dir)
    manifest: dict[str, Any] = {"seed": seed, "args": {"days": days, "skus": skus}, "files": {}}
    for tenant, files in data.items():
        manifest["files"][tenant] = {}
        for name, rows in files.items():
            path = out / tenant / name
            path.parent.mkdir(parents=True, exist_ok=True)
            content = rows_to_csv(rows).encode("utf-8")
            path.write_bytes(content)  # bytes, so the hash matches the file on every platform
            manifest["files"][tenant][name] = {"rows": len(rows), "sha256": hashlib.sha256(content).hexdigest()}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest
