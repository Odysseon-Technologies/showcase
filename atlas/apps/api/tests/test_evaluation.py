from __future__ import annotations

import json
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

from app.domain.forecasting import Series
from app.evaluation import evaluate, read_sales

START = date(2025, 1, 1)
WEEK = [5, 6, 7, 8, 12, 20, 18]


def weekly(days: int, scale: float = 1, noise: int = 0) -> Series:
    return Series(dates=[START + timedelta(days=i) for i in range(days)], values=[scale * WEEK[i % 7] + noise * ((i * 7919) % 5 - 2) for i in range(days)])


def test_missing_rows_and_stockouts_are_missing_not_zero(tmp_path):
    (tmp_path / "sales.csv").write_text(
        "date,sku_code,location_code,quantity_sold,stockout_flag,promotion,unit_price\n"
        "2025-01-01,A,W,3,False,False,1\n2025-01-02,A,W,0,True,False,1\n2025-01-04,A,W,0,False,False,1\n2025-01-05,B,W,2,False,False,1\n")
    series = read_sales(tmp_path / "sales.csv")
    assert series["A", "W"].values == [3, None, None, 0, None]  # B shows that the data runs to 5 January
    assert series["B", "W"].values == [2]


def test_a_perfect_pattern_has_no_error():
    result = evaluate({("A", "W"): weekly(150)}, 14)
    assert result["aggregate"]["selected"]["wape"] == pytest.approx(0, abs=1e-6)
    assert (result["test_start"], result["test_end"]) == (str(START + timedelta(days=136)), str(START + timedelta(days=149)))


def test_hidden_days_change_the_score_but_never_the_choice():
    series = weekly(180, noise=2)
    before = evaluate({("A", "W"): series}, 14)
    changed = Series(dates=series.dates, values=[*series.values[:-14], *[500.0] * 14])
    after = evaluate({("A", "W"): changed}, 14)
    for key in ("model", "validation_wape", "demand_class"):
        assert before["series"][0][key] == after["series"][0][key]
    assert after["aggregate"]["selected"]["mae"] > 400
    assert after["aggregate"]["selected"]["range"]["above"] == 14


def test_totals_add_up_and_short_series_are_listed():
    result = evaluate({("A", "W"): weekly(180, noise=2), ("B", "W"): weekly(180, scale=3, noise=1),
                       ("C", "W"): Series(dates=weekly(180).dates[-20:], values=weekly(180).values[-20:])}, 14)
    for name, column in (("selected", "test_abs_error"), ("seasonal_naive", "baseline_test_abs_error")):
        total = result["aggregate"][name]
        assert total["abs_error"] == pytest.approx(sum(row[column] for row in result["series"]))
        assert total["wape"] == pytest.approx(total["abs_error"] / total["actual"])
    assert sum(result["outcomes"].values()) == len(result["series"])
    assert len(result["series"]) + len(result["skipped"]) == 3
    interval = result["aggregate"]["selected"]["range"]
    assert sum(scores["selected"]["days"] for scores in result["classes"].values()) == result["aggregate"]["selected"]["days"]
    assert interval["inside"] + interval["below"] + interval["above"] == interval["days"]


def test_script_writes_numbers_and_report(tmp_path):
    folder = tmp_path / "data" / "shop"
    folder.mkdir(parents=True)
    series = weekly(120)
    folder.joinpath("sales.csv").write_text("date,sku_code,location_code,quantity_sold,stockout_flag\n" + "".join(
        f"{d},A,W,{v},False\n" for d, v in zip(series.dates, series.values)))
    (tmp_path / "data" / "manifest.json").write_text('{"seed": 1, "args": {}}')
    script = Path(__file__).parents[1] / "scripts" / "evaluate.py"
    subprocess.run([sys.executable, str(script), "--data", str(tmp_path / "data"), "--out", str(tmp_path / "r.json"),
                    "--report", str(tmp_path / "r.md"), "--horizon", "14"], check=True, capture_output=True)
    assert json.loads((tmp_path / "r.json").read_text())["tenants"]["shop"]["horizon"] == 14
    text = (tmp_path / "r.md").read_text()
    assert "The data is synthetic" in text and "| shop | Chosen models | 0.0% |" in text
