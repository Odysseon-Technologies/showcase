from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from app.models import (
    DatasetVersion, ForecastRun, ImportBatch, ImportBatchStatus, InventorySnapshot, Job, JobStatus, Location, RecommendationLine,
    RecommendationRun, Sku, Supplier, SupplierItem,
)

URL = "/api/v1/operations/summary"
DAY = date(2026, 1, 31)


def fill(db, s):
    """Two SKUs with stock at one location, one of them also at a second location; only SKU-1 has a price."""
    other = Sku(tenant_id=s.tenant_id, code="SKU-2", name="Two", unit="unit")
    second = Location(tenant_id=s.tenant_id, code="WH-2", name="Second")
    supplier = Supplier(tenant_id=s.tenant_id, code="SUP", name="S")
    version = DatasetVersion(tenant_id=s.tenant_id, checksum="c" * 64, as_of=DAY)
    job = Job(tenant_id=s.tenant_id, kind="forecast", status=JobStatus.succeeded)
    batches = [ImportBatch(tenant_id=s.tenant_id, kind="inventory", checksum=c * 64, status=status, rows_total=5, rows_valid=valid)
               for c, status, valid in (("a", ImportBatchStatus.committed, 5), ("b", ImportBatchStatus.rejected, 0))]
    db.add_all([other, second, supplier, version, job, *batches])
    db.flush()
    db.add(SupplierItem(tenant_id=s.tenant_id, supplier_id=supplier.id, sku_id=s.sku_id, lead_time_days=1, moq=0, pack_qty=1,
                        unit_cost=Decimal("2.50"), currency="INR"))
    for sku_id, location_id, day, on_hand in ((s.sku_id, s.location_id, 20, 999), (s.sku_id, s.location_id, 31, 20),
                                             (s.sku_id, second.id, 31, 4), (other.id, s.location_id, 31, 50)):
        db.add(InventorySnapshot(tenant_id=s.tenant_id, sku_id=sku_id, location_id=location_id, on_hand=on_hand, reserved=2,
                                 as_of=datetime(2026, 1, day, tzinfo=UTC)))
    run = ForecastRun(tenant_id=s.tenant_id, dataset_version_id=version.id, cutoff=DAY, horizon=28, config={}, seed=0, code_version="t",
                      status="recorded", job_id=job.id)
    db.add(run)
    db.flush()
    plan = RecommendationRun(tenant_id=s.tenant_id, forecast_run_id=run.id, planning_date=DAY,
                             scenario={"data_revision": 1, "currency": "INR"})
    db.add(plan)
    db.flush()
    line = {"run_id": plan.id, "suggested_qty": 0, "reasons": {}}
    db.add_all([
        RecommendationLine(**line, sku_id=s.sku_id, location_id=s.location_id, order_qty=10, cost=25, currency="INR", expected_shortage_date=DAY, status="order"),
        RecommendationLine(**line, sku_id=s.sku_id, location_id=second.id, order_qty=4, cost=10, currency="INR", expected_shortage_date=DAY, status="order"),
        RecommendationLine(**line, sku_id=other.id, location_id=s.location_id, order_qty=0, status="withheld", flags=["no_supplier"]),
    ])
    db.commit()
    return second


def test_empty_workspace_has_no_invented_figures(client, workspace):
    body = client.get(URL, headers=workspace("a").headers).json()
    assert (body["has_data"], body["inventory"], body["plan"], body["forecast"], body["imports"]) == (False, None, None, None, [])


def test_figures_match_the_records(db, client, workspace):
    a, b = workspace("a"), workspace("b")
    second = fill(db, a)
    fill(db, b)
    body = client.get(f"{URL}?as_of=2026-02-02", headers=a.headers).json()
    stock = body["inventory"]
    assert (Decimal(stock["value"]), stock["pairs"], stock["pairs_without_price"]) == ((18 + 2) * Decimal("2.5"), 3, 1)
    assert (stock["counted_on"], stock["age_days"], stock["is_stale"]) == ("2026-01-31", 2, False)
    plan = body["plan"]
    assert (plan["at_risk_skus"], plan["order_lines"], Decimal(plan["total_cost"]), plan["withheld"], plan["is_current"]) == (
        1, 2, 35, {"no_supplier": 1}, True)
    assert (body["forecast"]["cutoff"], body["forecast"]["is_stale"], body["forecast"]["is_current"]) == ("2026-01-31", False, True)
    assert [(i["status"], i["rows_rejected"]) for i in body["imports"]] == [("rejected", 5)]  # the latest upload, even when refused

    later = client.get(URL, headers=a.headers, params={"as_of": str(DAY + timedelta(days=8))}).json()
    assert later["forecast"]["is_stale"] and later["inventory"]["is_stale"]
    here = client.get(URL, headers=a.headers, params={"as_of": "2026-02-02", "location_id": second.id}).json()
    assert (here["location_code"], Decimal(here["inventory"]["value"]), here["plan"]["order_lines"]) == ("WH-2", 5, 1)
    assert client.get(URL, headers=b.headers, params={"location_id": second.id}).status_code == 404


def test_old_counts_and_orders_in_other_currencies_are_not_hidden(db, client, workspace):
    a = workspace("a")
    second = fill(db, a)
    db.add(InventorySnapshot(tenant_id=a.tenant_id, sku_id=a.sku_id, location_id=second.id, on_hand=4, reserved=2, as_of=datetime(2026, 2, 5, tzinfo=UTC)))
    line = db.query(RecommendationLine).filter(RecommendationLine.location_id == second.id).one()
    line.currency = "USD"
    db.commit()
    body = client.get(f"{URL}?as_of=2026-02-05", headers=a.headers).json()
    assert (body["inventory"]["is_stale"], body["inventory"]["stale_pairs"], body["inventory"]["pairs"]) == (False, 2, 3)
    assert (body["plan"]["total_cost"], body["plan"]["order_lines"], body["plan"]["other_currency_lines"]) == ("25.0000", 2, 1)


def test_newer_sales_make_the_latest_forecast_out_of_date(db, client, workspace):
    a = workspace("a")
    fill(db, a)
    db.add(ImportBatch(tenant_id=a.tenant_id, kind="sales", checksum="s" * 64, status=ImportBatchStatus.committed, rows_total=1, rows_valid=1))
    db.commit()
    forecast = client.get(f"{URL}?as_of=2026-02-02", headers=a.headers).json()["forecast"]
    assert (forecast["is_stale"], forecast["is_current"]) == (False, False)
