"""Measure forecasts on a final period that played no part in choosing the models."""

from __future__ import annotations

import csv
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from app.domain.forecasting import Fold, Series, classify_intermittency, usual_sales
from app.domain.intervals import forecast_ranges
from app.domain.metrics import mase, pinball_loss, wape
from app.domain.selection import CANDIDATES, select_model
from app.services.forecasting_service import BASELINE, FOLDS, MIN_TRAIN, SELECTED, backtest

Key = tuple[str, str]  # sku_code, location_code
ALL = "all"
CLASSES = ("smooth", "erratic", "intermittent", "lumpy", "no_demand")


def read_sales(path: Path) -> dict[Key, Series]:
    """Daily series from a sales.csv. As in the product, a day without a row or with a stockout is missing, not zero."""
    observed: dict[Key, dict[date, float | None]] = defaultdict(dict)
    promoted: dict[Key, set[date]] = defaultdict(set)
    with path.open(encoding="utf-8", newline="") as file:
        for row in csv.DictReader(file):
            if (row.get("promotion") or "").strip().lower() in ("true", "1"):
                promoted[row["sku_code"], row["location_code"]].add(date.fromisoformat(row["date"]))
            out = row["stockout_flag"].strip().lower() in ("true", "1")
            observed[row["sku_code"], row["location_code"]][date.fromisoformat(row["date"])] = None if out else float(row["quantity_sold"])
    last = max(day for days in observed.values() for day in days)
    result = {}
    for key, days in observed.items():
        first = min(days)
        dates = [first + timedelta(days=i) for i in range((last - first).days + 1)]
        result[key] = Series(dates=dates, values=[days.get(d) for d in dates], promoted=frozenset(promoted[key]))
    return result


@dataclass
class Tally:
    """Sums over many series. The ratios are taken once, at the end, so that large items weigh more than small ones."""

    series: int = 0
    days: int = 0
    actual: float = 0.0
    absolute: float = 0.0
    signed: float = 0.0
    period: float = 0.0  # error in the total of the whole hidden period, per series
    scaled: list[float] = field(default_factory=list)  # MASE, per series
    ranged: int = 0
    below: int = 0
    above: int = 0
    width: float = 0.0
    loss: float = 0.0

    def add(self, hidden: list[float | None], point: list[float], folds: list[Fold], history: list[float | None]) -> None:
        pairs = [(a, f) for a, f in zip(hidden, point) if a is not None]
        self.series += 1
        self.days += len(pairs)
        self.actual += sum(a for a, _ in pairs)
        self.absolute += sum(abs(f - a) for a, f in pairs)
        self.signed += sum(f - a for a, f in pairs)
        self.period += abs(sum(f - a for a, f in pairs))
        scaled = mase(hidden, point, history, season=7)
        self.scaled += [] if scaled is None else [scaled]
        for actual, middle, band in zip(hidden, point, forecast_ranges(point, folds)):
            if actual is None or band is None:
                continue
            low, high = round(band[0], 3), round(band[1], 3)  # as stored for the product
            self.ranged += 1
            self.below += actual < low
            self.above += actual > high
            self.width += high - low
            self.loss += sum(pinball_loss([actual], [value], q) for q, value in ((0.1, low), (0.5, middle), (0.9, high))) / 3

    def result(self) -> dict[str, Any]:
        def ratio(top: float, bottom: float) -> float | None:
            return top / bottom if bottom else None

        return {
            "series": self.series, "days": self.days, "actual": self.actual, "abs_error": self.absolute, "signed_error": self.signed,
            "period_abs_error": self.period, "period_error": ratio(self.period, self.actual), "wape": ratio(self.absolute, self.actual),
            "bias": ratio(self.signed, self.actual), "mae": ratio(self.absolute, self.days), "mase": ratio(sum(self.scaled), len(self.scaled)),
            "range": {"days": self.ranged, "inside": self.ranged - self.below - self.above, "below": self.below, "above": self.above,
                      "coverage": ratio(self.ranged - self.below - self.above, self.ranged), "width": ratio(self.width, self.ranged),
                      "pinball": ratio(self.loss, self.ranged)},
        }


def evaluate(series: dict[Key, Series], horizon: int) -> dict[str, Any]:
    """Hide the last `horizon` days, choose a model for each series on the days before, then forecast the hidden days once."""
    started = time.perf_counter()
    last = max(s.dates[-1] for s in series.values())
    tallies: dict[tuple[str, str], Tally] = defaultdict(Tally)  # demand class or ALL, and whose forecast
    rows: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    for (sku, location), full in sorted(series.items()):
        # The chosen model learns from usual days only. The baseline repeats what was sold, and the hidden days keep their campaigns.
        recorded = Series(full.dates[:-horizon], full.values[:-horizon], full.promoted)
        known = usual_sales(recorded)
        hidden = full.values[-horizon:]
        selection = select_model(known, horizon, folds=FOLDS, min_train=MIN_TRAIN)
        models = {SELECTED: selection.chosen, BASELINE: BASELINE}
        learned = {SELECTED: known, BASELINE: recorded}
        forecasts = {name: CANDIDATES[model](learned[name], horizon) for name, model in models.items()}
        failed = next((f for f in forecasts.values() if f.status != "ok"), None)
        if failed or all(a is None for a in hidden):
            skipped.append({"sku_code": sku, "location_code": location, "reason": (failed and failed.reason) or "No sales in the test period"})
            continue
        demand_class = classify_intermittency(known)
        folds = {SELECTED: selection.folds.get(selection.chosen) or backtest(known, selection.chosen, horizon),
                 BASELINE: backtest(recorded, BASELINE, horizon)}
        for name, forecast in forecasts.items():
            for group in (ALL, demand_class):
                tallies[group, name].add(hidden, forecast.point, folds[name], recorded.values)
        errors = {name: sum(abs(f - a) for a, f in zip(hidden, forecast.point) if a is not None) for name, forecast in forecasts.items()}
        rows.append({
            "sku_code": sku, "location_code": location, "demand_class": demand_class, "model": selection.chosen,
            "validation_wape": wape([a for fold in folds[SELECTED] for a in fold.actual], [f for fold in folds[SELECTED] for f in fold.forecast]),
            "test_abs_error": errors[SELECTED], "baseline_test_abs_error": errors[BASELINE],
        })

    def outcome(row: dict[str, Any]) -> str:
        difference = row["test_abs_error"] - row["baseline_test_abs_error"]
        return "ties" if abs(difference) < 1e-9 else "baseline_wins" if difference > 0 else "selected_wins"

    outcomes = Counter(outcome(row) for row in rows)

    def scores(group: str) -> dict[str, Any]:
        return {name: tallies[group, name].result() for name in (SELECTED, BASELINE)}

    return {
        "horizon": horizon, "folds": FOLDS, "test_start": (last - timedelta(days=horizon - 1)).isoformat(), "test_end": last.isoformat(),
        "aggregate": scores(ALL),
        "classes": {name: scores(name) for name in CLASSES if (name, SELECTED) in tallies},
        "outcomes": {name: outcomes[name] for name in ("selected_wins", "baseline_wins", "ties")},
        "models": dict(Counter(row["model"] for row in rows).most_common()),
        "series": rows, "skipped": skipped, "runtime_seconds": round(time.perf_counter() - started, 1),
    }
