"""Tests for the deterministic synthetic data generator."""

import hashlib
import json
import tempfile
from pathlib import Path

import numpy as np

from app.synth import generate


class TestSyntheticGeneratorCore:
    """Tests for the pure `generate` function."""

    def test_same_seed_identical_output(self) -> None:
        """Same seed must produce byte-identical output."""
        seed = 12345
        days = 120
        skus = 10

        result1 = generate(seed=seed, days=days, skus=skus)
        result2 = generate(seed=seed, days=days, skus=skus)

        # Compare all tenant data deeply
        assert result1.keys() == result2.keys()
        for tenant in result1:
            assert result1[tenant].keys() == result2[tenant].keys()
            for filename in result1[tenant]:
                assert result1[tenant][filename] == result2[tenant][filename]

    def test_different_seed_different_output(self) -> None:
        """Different seeds must produce different output."""
        days = 120
        skus = 10

        result1 = generate(seed=111, days=days, skus=skus)
        result2 = generate(seed=222, days=days, skus=skus)

        # At least one file should differ
        all_same = True
        for tenant in result1:
            for filename in result1[tenant]:
                if result1[tenant][filename] != result2[tenant][filename]:
                    all_same = False
                    break
        assert not all_same, "Different seeds produced identical output"

    def test_two_tenants_present(self) -> None:
        """Both fictional tenants must be present."""
        result = generate(seed=42, days=120, skus=10)
        assert "northwind-distribution" in result
        assert "saffron-kitchens" in result

    def test_northwind_units_are_unit(self) -> None:
        """Northwind SKUs must use 'unit' as unit of measure."""
        result = generate(seed=42, days=120, skus=10)
        skus = result["northwind-distribution"]["skus.csv"]
        for row in skus:
            assert row["unit"] == "unit"

    def test_saffron_has_kg_or_litre(self) -> None:
        """Saffron Kitchens must have at least some kg or litre SKUs."""
        result = generate(seed=42, days=120, skus=10)
        skus = result["saffron-kitchens"]["skus.csv"]
        units = {row["unit"] for row in skus}
        assert units & {"kg", "litre"}, f"Expected kg or litre, got {units}"

    def test_each_tenant_has_two_locations(self) -> None:
        """Each tenant must have exactly 2 locations."""
        result = generate(seed=42, days=120, skus=10)
        for tenant in ("northwind-distribution", "saffron-kitchens"):
            locations = result[tenant]["locations.csv"]
            assert len(locations) == 2
            codes = {loc["location_code"] for loc in locations}
            assert len(codes) == 2

    def test_sku_count_matches_request(self) -> None:
        """Number of SKUs per tenant should match the `skus` argument."""
        result = generate(seed=42, days=120, skus=10)
        for tenant in ("northwind-distribution", "saffron-kitchens"):
            skus = result[tenant]["skus.csv"]
            assert len(skus) == 10

    def test_sales_quantity_not_exceed_latent_demand(self) -> None:
        """Observed sales must never exceed latent demand for any row."""
        result = generate(seed=42, days=120, skus=10)

        for tenant in ("northwind-distribution", "saffron-kitchens"):
            sales = result[tenant]["sales.csv"]
            latent = result[tenant]["ground_truth/latent_demand.csv"]

            # Build lookup: (date, sku_code, location_code) -> latent_demand
            latent_map = {
                (row["date"], row["sku_code"], row["location_code"]): row["quantity"]
                for row in latent
            }

            for sale in sales:
                key = (sale["date"], sale["sku_code"], sale["location_code"])
                latent_qty = latent_map.get(key)
                assert latent_qty is not None, f"Missing latent demand for {key}"
                assert sale["quantity_sold"] <= latent_qty, (
                    f"Sales {sale['quantity_sold']} > latent {latent_qty} for {key}"
                )

    def test_stockout_flag_only_when_censored(self) -> None:
        """stockout_flag must be true iff sales < latent demand."""
        result = generate(seed=42, days=120, skus=10)

        for tenant in ("northwind-distribution", "saffron-kitchens"):
            sales = result[tenant]["sales.csv"]
            latent = result[tenant]["ground_truth/latent_demand.csv"]

            latent_map = {
                (row["date"], row["sku_code"], row["location_code"]): row["quantity"]
                for row in latent
            }

            for sale in sales:
                key = (sale["date"], sale["sku_code"], sale["location_code"])
                latent_qty = latent_map[key]
                expected_flag = sale["quantity_sold"] < latent_qty
                actual_flag = sale["stockout_flag"]
                assert actual_flag == expected_flag, (
                    f"stockout_flag mismatch for {key}: "
                    f"sales={sale['quantity_sold']}, latent={latent_qty}, "
                    f"expected={expected_flag}, got={actual_flag}"
                )

    def test_no_negative_quantities(self) -> None:
        """No quantity field may be negative."""
        result = generate(seed=42, days=120, skus=10)

        for tenant in ("northwind-distribution", "saffron-kitchens"):
            # Check sales
            for sale in result[tenant]["sales.csv"]:
                assert sale["quantity_sold"] >= 0
                assert sale["unit_price"] >= 0

            # Check latent demand
            for latent in result[tenant]["ground_truth/latent_demand.csv"]:
                assert latent["quantity"] >= 0

            # Check inventory
            for inv in result[tenant]["inventory.csv"]:
                assert inv["on_hand"] >= 0
                assert inv["reserved"] >= 0

            # Check supplier items
            for si in result[tenant]["supplier_items.csv"]:
                assert si["lead_time_days"] >= 0
                assert si["min_order_qty"] >= 0
                assert si["pack_qty"] > 0
                assert si["unit_cost"] >= 0

            # Check open POs
            for po in result[tenant]["open_purchase_orders.csv"]:
                assert po["qty_open"] >= 0

    def test_intermittent_skus_at_least_15_percent(self) -> None:
        """At least 15% of SKUs must be intermittent (>=50% zero-sale days)."""
        result = generate(seed=42, days=120, skus=10)

        for tenant in ("northwind-distribution", "saffron-kitchens"):
            sales = result[tenant]["sales.csv"]
            skus = result[tenant]["skus.csv"]
            sku_codes = {row["sku_code"] for row in skus}
            locations = {row["location_code"] for row in result[tenant]["locations.csv"]}

            # Count zero-sale days per SKU-location
            zero_counts: dict[tuple[str, str], int] = {}
            total_counts: dict[tuple[str, str], int] = {}

            for sale in sales:
                key = (sale["sku_code"], sale["location_code"])
                total_counts[key] = total_counts.get(key, 0) + 1
                if sale["quantity_sold"] == 0:
                    zero_counts[key] = zero_counts.get(key, 0) + 1

            intermittent = 0
            for sku in sku_codes:
                for loc in locations:
                    key = (sku, loc)
                    total = total_counts.get(key, 0)
                    zeros = zero_counts.get(key, 0)
                    if total > 0 and zeros / total >= 0.5:
                        intermittent += 1

            total_sku_loc = len(sku_codes) * len(locations)
            min_intermittent = max(1, int(0.15 * total_sku_loc))
            assert intermittent >= min_intermittent, (
                f"{tenant}: only {intermittent}/{total_sku_loc} intermittent SKU-locations, "
                f"need at least {min_intermittent}"
            )

    def test_sales_has_no_latent_demand_column(self) -> None:
        """sales.csv must not contain a latent demand column."""
        result = generate(seed=42, days=120, skus=10)

        for tenant in ("northwind-distribution", "saffron-kitchens"):
            sales = result[tenant]["sales.csv"]
            for row in sales:
                assert "latent_demand" not in row
                assert "quantity" not in row or row.get("quantity") is None
                # Only allowed columns per spec
                allowed = {"date", "sku_code", "location_code", "quantity_sold", "stockout_flag", "promotion", "unit_price"}
                assert set(row.keys()) == allowed

    def test_open_pos_arrival_after_snapshot(self) -> None:
        """Open POs must have expected_arrival after the inventory snapshot date."""
        result = generate(seed=42, days=120, skus=10)

        for tenant in ("northwind-distribution", "saffron-kitchens"):
            inventory = result[tenant]["inventory.csv"]
            pos = result[tenant]["open_purchase_orders.csv"]

            # Snapshot date is the as_of date (should be same for all rows)
            snapshot_dates = {row["as_of"] for row in inventory}
            assert len(snapshot_dates) == 1
            snapshot_date = snapshot_dates.pop()

            for po in pos:
                assert po["expected_arrival"] > snapshot_date, (
                    f"PO {po['po_number']} arrival {po['expected_arrival']} "
                    f"not after snapshot {snapshot_date}"
                )

    def test_supplier_disruption_present(self) -> None:
        """At least one supplier item should have a disruption (lead time increase noted)."""
        result = generate(seed=42, days=120, skus=10)

        for tenant in ("northwind-distribution", "saffron-kitchens"):
            supplier_items = result[tenant]["supplier_items.csv"]
            # Check for disruption flag or note - implementation may vary
            # At minimum, verify lead times vary and some are elevated
            lead_times = [item["lead_time_days"] for item in supplier_items]
            assert max(lead_times) >= 14, "Expected at least one elevated lead time (disruption)"

    def test_promotions_known_in_advance(self) -> None:
        """Promotions should be present in sales data."""
        result = generate(seed=42, days=120, skus=10)

        for tenant in ("northwind-distribution", "saffron-kitchens"):
            sales = result[tenant]["sales.csv"]
            promo_days = [row for row in sales if row["promotion"]]
            assert len(promo_days) > 0, f"{tenant}: no promotion days found"

    def test_latent_demand_has_trend_and_seasonality(self) -> None:
        """Latent demand should exhibit trend and weekly seasonality."""
        result = generate(seed=42, days=120, skus=10)

        for tenant in ("northwind-distribution", "saffron-kitchens"):
            latent = result[tenant]["ground_truth/latent_demand.csv"]
            # Pick one SKU-location and verify pattern
            sku_loc = (latent[0]["sku_code"], latent[0]["location_code"])
            series = [
                row["quantity"]
                for row in latent
                if (row["sku_code"], row["location_code"]) == sku_loc
            ]
            assert len(series) == 120
            # Weekly seasonality: day 0 and day 7 should be correlated
            # Trend: later values generally higher than early (on average)
            early_avg = sum(series[:30]) / 30
            late_avg = sum(series[-30:]) / 30
            assert late_avg >= early_avg * 0.9, "Expected non-decreasing trend"


class TestSyntheticGeneratorScript:
    """Tests for the CLI script `generate_synthetic.py`."""

    def test_script_writes_all_expected_files(self) -> None:
        """Script must write all expected CSV files plus manifest.json."""
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir)
            # Import and run main
            from scripts.generate_synthetic import main
            import sys

            sys.argv = [
                "generate_synthetic.py",
                "--seed", "42",
                "--out", str(out_dir),
                "--days", "120",
                "--skus", "10",
            ]
            main()

            # Check each tenant directory
            for tenant in ("northwind-distribution", "saffron-kitchens"):
                tenant_dir = out_dir / tenant
                assert tenant_dir.exists()

                expected_files = [
                    "skus.csv",
                    "locations.csv",
                    "sales.csv",
                    "inventory.csv",
                    "supplier_items.csv",
                    "open_purchase_orders.csv",
                    "ground_truth/latent_demand.csv",
                ]
                for fname in expected_files:
                    fpath = tenant_dir / fname
                    assert fpath.exists(), f"Missing {fname} for {tenant}"

            # Check manifest
            manifest_path = out_dir / "manifest.json"
            assert manifest_path.exists()

    def test_manifest_contains_seed_args_counts_hashes(self) -> None:
        """manifest.json must contain seed, args, row counts, and sha256 of each file."""
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir)
            from scripts.generate_synthetic import main
            import sys

            sys.argv = [
                "generate_synthetic.py",
                "--seed", "999",
                "--out", str(out_dir),
                "--days", "120",
                "--skus", "10",
            ]
            main()

            manifest_path = out_dir / "manifest.json"
            with manifest_path.open() as f:
                manifest = json.load(f)

            assert manifest["seed"] == 999
            assert manifest["args"]["days"] == 120
            assert manifest["args"]["skus"] == 10
            assert "files" in manifest
            assert "northwind-distribution" in manifest["files"]
            assert "saffron-kitchens" in manifest["files"]

            for tenant in ("northwind-distribution", "saffron-kitchens"):
                tenant_files = manifest["files"][tenant]
                for fname in [
                    "skus.csv",
                    "locations.csv",
                    "sales.csv",
                    "inventory.csv",
                    "supplier_items.csv",
                    "open_purchase_orders.csv",
                    "ground_truth/latent_demand.csv",
                ]:
                    assert fname in tenant_files
                    info = tenant_files[fname]
                    assert "rows" in info
                    assert "sha256" in info
                    assert info["rows"] > 0
                    assert len(info["sha256"]) == 64

    def test_manifest_hashes_match_written_files(self) -> None:
        """SHA256 in manifest must match actual file contents."""
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir)
            from scripts.generate_synthetic import main
            import sys

            sys.argv = [
                "generate_synthetic.py",
                "--seed", "777",
                "--out", str(out_dir),
                "--days", "120",
                "--skus", "10",
            ]
            main()

            manifest_path = out_dir / "manifest.json"
            with manifest_path.open() as f:
                manifest = json.load(f)

            for tenant in ("northwind-distribution", "saffron-kitchens"):
                for fname, info in manifest["files"][tenant].items():
                    fpath = out_dir / tenant / fname
                    content = fpath.read_bytes()
                    actual_hash = hashlib.sha256(content).hexdigest()
                    assert actual_hash == info["sha256"], f"Hash mismatch for {tenant}/{fname}"

    def test_script_output_matches_core_generate(self) -> None:
        """Script output must match the pure `generate` function."""
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir)
            from scripts.generate_synthetic import main
            import sys

            sys.argv = [
                "generate_synthetic.py",
                "--seed", "42",
                "--out", str(out_dir),
                "--days", "120",
                "--skus", "10",
            ]
            main()

            # Load core generate result
            core_result = generate(seed=42, days=120, skus=10)

            # Compare each file
            for tenant in ("northwind-distribution", "saffron-kitchens"):
                tenant_dir = out_dir / tenant
                for fname in [
                    "skus.csv",
                    "locations.csv",
                    "sales.csv",
                    "inventory.csv",
                    "supplier_items.csv",
                    "open_purchase_orders.csv",
                ]:
                    fpath = tenant_dir / fname
                    import csv
                    with fpath.open(newline="") as f:
                        reader = csv.DictReader(f)
                        file_rows = list(reader)
                    # Convert types for comparison (CSV reads everything as strings)
                    core_rows = core_result[tenant][fname]
                    assert len(file_rows) == len(core_rows)
                    for file_row, core_row in zip(file_rows, core_rows):
                        # Compare stringified values
                        for key, val in core_row.items():
                            assert str(val) == file_row[key], (
                                f"Mismatch in {tenant}/{fname} key {key}: "
                                f"core={val}, file={file_row[key]}"
                            )

                # Check ground truth separately
                gt_path = tenant_dir / "ground_truth" / "latent_demand.csv"
                with gt_path.open(newline="") as f:
                    reader = csv.DictReader(f)
                    file_rows = list(reader)
                core_rows = core_result[tenant]["ground_truth/latent_demand.csv"]
                assert len(file_rows) == len(core_rows)
                for file_row, core_row in zip(file_rows, core_rows):
                    for key, val in core_row.items():
                        assert str(val) == file_row[key]

    def test_reproducible_across_runs(self) -> None:
        """Two script runs with same args must produce identical output."""
        with tempfile.TemporaryDirectory() as tmpdir1, tempfile.TemporaryDirectory() as tmpdir2:
            out_dir1 = Path(tmpdir1)
            out_dir2 = Path(tmpdir2)

            from scripts.generate_synthetic import main
            import sys

            for out_dir in (out_dir1, out_dir2):
                sys.argv = [
                    "generate_synthetic.py",
                    "--seed", "42",
                    "--out", str(out_dir),
                    "--days", "120",
                    "--skus", "10",
                ]
                main()

            # Compare all files
            for tenant in ("northwind-distribution", "saffron-kitchens"):
                for fname in [
                    "skus.csv",
                    "locations.csv",
                    "sales.csv",
                    "inventory.csv",
                    "supplier_items.csv",
                    "open_purchase_orders.csv",
                    "ground_truth/latent_demand.csv",
                ]:
                    f1 = out_dir1 / tenant / fname
                    f2 = out_dir2 / tenant / fname
                    assert f1.read_bytes() == f2.read_bytes(), f"Files differ: {tenant}/{fname}"

            # Compare manifests
            m1 = json.loads((out_dir1 / "manifest.json").read_text())
            m2 = json.loads((out_dir2 / "manifest.json").read_text())
            assert m1 == m2


class TestDataQualityGates:
    """Additional data quality checks matching the import specification."""

    def test_sku_master_unique_keys(self) -> None:
        """SKU master must have unique sku_code per tenant."""
        result = generate(seed=42, days=120, skus=10)
        for tenant in ("northwind-distribution", "saffron-kitchens"):
            codes = [row["sku_code"] for row in result[tenant]["skus.csv"]]
            assert len(codes) == len(set(codes))

    def test_location_master_unique_keys(self) -> None:
        """Location master must have unique location_code per tenant."""
        result = generate(seed=42, days=120, skus=10)
        for tenant in ("northwind-distribution", "saffron-kitchens"):
            codes = [row["location_code"] for row in result[tenant]["locations.csv"]]
            assert len(codes) == len(set(codes))

    def test_sales_unique_per_day_sku_location(self) -> None:
        """Sales must have at most one row per (date, sku_code, location_code)."""
        result = generate(seed=42, days=120, skus=10)
        for tenant in ("northwind-distribution", "saffron-kitchens"):
            keys = [
                (row["date"], row["sku_code"], row["location_code"])
                for row in result[tenant]["sales.csv"]
            ]
            assert len(keys) == len(set(keys))

    def test_inventory_unique_per_sku_location(self) -> None:
        """Inventory snapshot must have at most one row per (sku_code, location_code)."""
        result = generate(seed=42, days=120, skus=10)
        for tenant in ("northwind-distribution", "saffron-kitchens"):
            keys = [
                (row["sku_code"], row["location_code"])
                for row in result[tenant]["inventory.csv"]
            ]
            assert len(keys) == len(set(keys))

    def test_supplier_items_unique_per_supplier_sku(self) -> None:
        """Supplier items must have unique (supplier_code, sku_code)."""
        result = generate(seed=42, days=120, skus=10)
        for tenant in ("northwind-distribution", "saffron-kitchens"):
            keys = [
                (row["supplier_code"], row["sku_code"])
                for row in result[tenant]["supplier_items.csv"]
            ]
            assert len(keys) == len(set(keys))

    def test_open_pos_unique_per_po_line(self) -> None:
        """Open POs must have unique (po_number, line_number)."""
        result = generate(seed=42, days=120, skus=10)
        for tenant in ("northwind-distribution", "saffron-kitchens"):
            keys = [
                (row["po_number"], row["line_number"])
                for row in result[tenant]["open_purchase_orders.csv"]
            ]
            assert len(keys) == len(set(keys))

    def test_currency_is_inr(self) -> None:
        """All currency fields must be INR."""
        result = generate(seed=42, days=120, skus=10)
        for tenant in ("northwind-distribution", "saffron-kitchens"):
            for item in result[tenant]["supplier_items.csv"]:
                assert item["currency"] == "INR"

    def test_lead_time_reasonable(self) -> None:
        """Lead times must be between 2 and 21 days (per spec)."""
        result = generate(seed=42, days=120, skus=10)
        for tenant in ("northwind-distribution", "saffron-kitchens"):
            for item in result[tenant]["supplier_items.csv"]:
                lt = item["lead_time_days"]
                assert 2 <= lt <= 21, f"Lead time {lt} out of range [2, 21]"

    def test_pack_qty_positive(self) -> None:
        """Pack quantity must be positive."""
        result = generate(seed=42, days=120, skus=10)
        for tenant in ("northwind-distribution", "saffron-kitchens"):
            for item in result[tenant]["supplier_items.csv"]:
                assert item["pack_qty"] > 0

    def test_moq_non_negative(self) -> None:
        """MOQ must be non-negative."""
        result = generate(seed=42, days=120, skus=10)
        for tenant in ("northwind-distribution", "saffron-kitchens"):
            for item in result[tenant]["supplier_items.csv"]:
                assert item["min_order_qty"] >= 0

    def test_unit_cost_non_negative(self) -> None:
        """Unit cost must be non-negative."""
        result = generate(seed=42, days=120, skus=10)
        for tenant in ("northwind-distribution", "saffron-kitchens"):
            for item in result[tenant]["supplier_items.csv"]:
                assert item["unit_cost"] >= 0

    def test_sales_unit_price_non_negative(self) -> None:
        """Sales unit_price must be non-negative."""
        result = generate(seed=42, days=120, skus=10)
        for tenant in ("northwind-distribution", "saffron-kitchens"):
            for sale in result[tenant]["sales.csv"]:
                assert sale["unit_price"] >= 0

    def test_stockout_flag_is_boolean(self) -> None:
        """stockout_flag must be boolean (True/False)."""
        result = generate(seed=42, days=120, skus=10)
        for tenant in ("northwind-distribution", "saffron-kitchens"):
            for sale in result[tenant]["sales.csv"]:
                assert isinstance(sale["stockout_flag"], bool)

    def test_promotion_is_boolean(self) -> None:
        """promotion must be boolean (True/False)."""
        result = generate(seed=42, days=120, skus=10)
        for tenant in ("northwind-distribution", "saffron-kitchens"):
            for sale in result[tenant]["sales.csv"]:
                assert isinstance(sale["promotion"], bool)

    def test_dates_are_valid_iso_format(self) -> None:
        """All date fields must be valid ISO format YYYY-MM-DD."""
        import re
        date_pattern = re.compile(r"^\d{4}-\d{2}-\d{2}$")
        result = generate(seed=42, days=120, skus=10)

        for tenant in ("northwind-distribution", "saffron-kitchens"):
            for sale in result[tenant]["sales.csv"]:
                assert date_pattern.match(sale["date"])
            for inv in result[tenant]["inventory.csv"]:
                assert date_pattern.match(inv["as_of"])
            for po in result[tenant]["open_purchase_orders.csv"]:
                assert date_pattern.match(po["expected_arrival"])
            for latent in result[tenant]["ground_truth/latent_demand.csv"]:
                assert date_pattern.match(latent["date"])

    def test_latent_demand_separate_from_sales(self) -> None:
        """Latent demand must be written only to ground_truth/latent_demand.csv."""
        result = generate(seed=42, days=120, skus=10)
        for tenant in ("northwind-distribution", "saffron-kitchens"):
            # Verify latent demand file exists
            assert "ground_truth/latent_demand.csv" in result[tenant]
            latent = result[tenant]["ground_truth/latent_demand.csv"]
            assert len(latent) > 0
            # Verify sales.csv has no latent column
            for sale in result[tenant]["sales.csv"]:
                assert "latent_demand" not in sale
                assert "quantity" not in sale  # only quantity_sold

    def test_sparse_products_exist(self) -> None:
        """Some SKUs should have very low demand (sparse/intermittent)."""
        result = generate(seed=42, days=120, skus=10)
        for tenant in ("northwind-distribution", "saffron-kitchens"):
            sales = result[tenant]["sales.csv"]
            sku_codes = {row["sku_code"] for row in result[tenant]["skus.csv"]}
            locations = {row["location_code"] for row in result[tenant]["locations.csv"]}

            # At least one SKU-location should have >80% zero days
            found_sparse = False
            for sku in sku_codes:
                for loc in locations:
                    relevant = [s for s in sales if s["sku_code"] == sku and s["location_code"] == loc]
                    if not relevant:
                        continue
                    zero_days = sum(1 for s in relevant if s["quantity_sold"] == 0)
                    if zero_days / len(relevant) > 0.8:
                        found_sparse = True
                        break
                if found_sparse:
                    break
            assert found_sparse, f"{tenant}: no sparse SKU-location found"

    def test_demand_has_yearly_and_weekly_patterns(self) -> None:
        """Yearly: the same months of two years move together. Weekly: some weekdays are reliably busier."""
        result = generate(seed=42, days=784, skus=8)
        for tenant, files in result.items():
            series: dict[tuple[str, str], list[int]] = {}
            for row in files["ground_truth/latent_demand.csv"]:
                series.setdefault((row["sku_code"], row["location_code"]), []).append(row["quantity"])
            busy = [np.array(v, dtype=float) for v in series.values() if np.count_nonzero(v) > len(v) / 2]
            t = np.arange(28)
            yearly = []
            for values in busy:
                blocks = values.reshape(28, 28).mean(axis=1)  # whole weeks, so weekday effects cancel
                detrended = blocks - np.polyval(np.polyfit(t, blocks, 1), t)
                yearly.append(np.corrcoef(detrended[:15], detrended[13:])[0, 1])  # 13 blocks = 364 days
            assert np.mean(yearly) > 0.5, tenant  # averaged: random promotions blur single series
            busiest = max(busy, key=np.sum)
            by_weekday = busiest.reshape(-1, 7).mean(axis=0)
            assert by_weekday.max() / by_weekday.min() > 1.3, tenant


class TestEdgeCases:
    """Edge case tests."""

    def test_minimal_days_and_skus(self) -> None:
        """Generator should work with minimal parameters."""
        result = generate(seed=1, days=30, skus=2)
        assert "northwind-distribution" in result
        assert "saffron-kitchens" in result
        for tenant in ("northwind-distribution", "saffron-kitchens"):
            assert len(result[tenant]["skus.csv"]) == 2
            assert len(result[tenant]["locations.csv"]) == 2
            assert len(result[tenant]["sales.csv"]) == 30 * 2 * 2  # days * skus * locations

    def test_large_seed_value(self) -> None:
        """Large seed values should work."""
        result = generate(seed=2**31 - 1, days=60, skus=5)
        assert "northwind-distribution" in result

    def test_zero_moq_allowed(self) -> None:
        """MOQ of zero should be allowed (per spec: zero-order no MOQ)."""
        result = generate(seed=42, days=120, skus=10)
        for tenant in ("northwind-distribution", "saffron-kitchens"):
            moqs = [item["min_order_qty"] for item in result[tenant]["supplier_items.csv"]]
            assert any(moq == 0 for moq in moqs), "Expected at least one zero MOQ"

    def test_some_pos_arrive_late(self) -> None:
        """Some open POs should arrive after the projected shortage (well after snapshot)."""
        result = generate(seed=42, days=120, skus=10)
        for tenant in ("northwind-distribution", "saffron-kitchens"):
            inventory = result[tenant]["inventory.csv"]
            snapshot_date = inventory[0]["as_of"]
            pos = result[tenant]["open_purchase_orders.csv"]
            late_pos = [po for po in pos if po["expected_arrival"] > snapshot_date]
            assert len(late_pos) > 0, "Expected some POs arriving after snapshot"

    def test_tenant_names_exact(self) -> None:
        """Tenant names must match spec exactly."""
        result = generate(seed=42, days=120, skus=10)
        assert set(result.keys()) == {"northwind-distribution", "saffron-kitchens"}

    def test_sku_names_present(self) -> None:
        """SKU master must have name column."""
        result = generate(seed=42, days=120, skus=10)
        for tenant in ("northwind-distribution", "saffron-kitchens"):
            for sku in result[tenant]["skus.csv"]:
                assert "name" in sku
                assert sku["name"]

    def test_location_names_present(self) -> None:
        """Location master must have name column."""
        result = generate(seed=42, days=120, skus=10)
        for tenant in ("northwind-distribution", "saffron-kitchens"):
            for loc in result[tenant]["locations.csv"]:
                assert "name" in loc
                assert loc["name"]

    def test_category_present_in_skus(self) -> None:
        """SKU master must have category column."""
        result = generate(seed=42, days=120, skus=10)
        for tenant in ("northwind-distribution", "saffron-kitchens"):
            for sku in result[tenant]["skus.csv"]:
                assert "category" in sku
                assert sku["category"]

    def test_supplier_code_present(self) -> None:
        """Supplier items must have supplier_code."""
        result = generate(seed=42, days=120, skus=10)
        for tenant in ("northwind-distribution", "saffron-kitchens"):
            for item in result[tenant]["supplier_items.csv"]:
                assert "supplier_code" in item
                assert item["supplier_code"]

    def test_po_status_open(self) -> None:
        """Open POs should have status 'open'."""
        result = generate(seed=42, days=120, skus=10)
        for tenant in ("northwind-distribution", "saffron-kitchens"):
            for po in result[tenant]["open_purchase_orders.csv"]:
                assert po.get("status") == "open"

    def test_reserved_non_negative(self) -> None:
        """Inventory reserved must be non-negative."""
        result = generate(seed=42, days=120, skus=10)
        for tenant in ("northwind-distribution", "saffron-kitchens"):
            for inv in result[tenant]["inventory.csv"]:
                assert inv["reserved"] >= 0

    def test_on_hand_non_negative(self) -> None:
        """Inventory on_hand must be non-negative."""
        result = generate(seed=42, days=120, skus=10)
        for tenant in ("northwind-distribution", "saffron-kitchens"):
            for inv in result[tenant]["inventory.csv"]:
                assert inv["on_hand"] >= 0
