from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import delete, select

from app.models import (
    DatasetVersion, ForecastPoint, ForecastRun, ImportBatch, ImportBatchStatus, InventoryPolicy, InventorySnapshot,
    Job, JobStatus, ModelSelection, PoLine, PurchaseOrder, RecommendationLine, Role, Sku, Supplier, SupplierItem,
)

API = "/api/v1"


def _seed_plan(
    db, space, *, on_hand=20, reserved=4, unusable=1, daily_p50="10.000", uplift_pct=10, delay_days=1,
    lead_time_days=3, with_supplier=True, with_forecast=True,
):
    cutoff = date(2026, 11, 30)
    planning_date = date(2026, 12, 1)
    db.add(ImportBatch(
        tenant_id=space.tenant_id, kind="sales", checksum="a" * 64, status=ImportBatchStatus.committed,
        rows_total=1, rows_valid=1,
    ))
    version = DatasetVersion(tenant_id=space.tenant_id, as_of=cutoff, manifest={}, checksum="v" * 64)
    job = Job(tenant_id=space.tenant_id, kind="forecast", status=JobStatus.succeeded)
    db.add_all([version, job])
    db.flush()

    forecast_run = ForecastRun(
        tenant_id=space.tenant_id, dataset_version_id=version.id, cutoff=cutoff, horizon=10, config={}, seed=0,
        code_version="0.3.0", status="recorded", job_id=job.id,
    )
    db.add(forecast_run)
    db.flush()

    if with_forecast:
        db.add(ModelSelection(
            run_id=forecast_run.id, sku_id=space.sku_id, location_id=space.location_id,
            model="naive", status="ok", demand_class="smooth", reason="test",
        ))
        db.add_all([
            ForecastPoint(
                run_id=forecast_run.id, sku_id=space.sku_id, location_id=space.location_id,
                date=cutoff + timedelta(days=i + 1), model="naive", p50=Decimal(daily_p50),
            )
            for i in range(10)
        ])

    db.add(InventoryPolicy(tenant_id=space.tenant_id, review_interval_days=1, service_buffer_days=Decimal("0")))
    db.add(InventorySnapshot(
        tenant_id=space.tenant_id, sku_id=space.sku_id, location_id=space.location_id,
        as_of=datetime(2026, 12, 1, 0, 0, tzinfo=UTC), on_hand=on_hand, reserved=reserved, unusable=unusable,
    ))
    if with_supplier:
        supplier = Supplier(tenant_id=space.tenant_id, code="SUP-1", name="Supplier 1")
        db.add(supplier)
        db.flush()
        db.add(SupplierItem(
            tenant_id=space.tenant_id, supplier_id=supplier.id, sku_id=space.sku_id,
            lead_time_days=lead_time_days, moq=12, pack_qty=6, unit_cost=Decimal("25.00"), currency="INR",
        ))
    po = PurchaseOrder(tenant_id=space.tenant_id, po_number="PO-1")
    db.add(po)
    db.flush()
    db.add_all([
        PoLine(po_id=po.id, line_number=1, sku_id=space.sku_id, location_id=space.location_id,
               qty_open=50, expected_arrival=date(2026, 11, 28), status="open"),  # overdue: ignored
        PoLine(po_id=po.id, line_number=2, sku_id=space.sku_id, location_id=space.location_id,
               qty_open=10, expected_arrival=date(2026, 12, 2), status="open"),  # delayed +1 -> Dec 3
    ])
    db.commit()
    return forecast_run.id, planning_date.isoformat(), uplift_pct, delay_days


def _create_plan(client, headers, forecast_run_id, planning_date, uplift_pct, delay_days):
    scenario = client.post(f"{API}/scenarios", headers=headers, json={
        "name": "Projection test",
        "forecast_run_id": forecast_run_id,
        "params": {
            "demand_uplift_pct": uplift_pct,
            "supplier_delay_days": delay_days,
            "service_buffer_days": 0,
            "planning_date": planning_date,
        },
    }).json()
    run = client.post(f"{API}/scenarios/{scenario['id']}/recommendation-runs", headers=headers).json()
    lines = client.get(f"{API}/recommendation-runs/{run['id']}/lines", headers=headers).json()
    return run["id"], lines[0]["id"]


def test_projection_matches_plan_inputs_and_reflects_override(db, client, workspace):
    a = workspace("a")
    forecast_run_id, planning_date, uplift_pct, delay_days = _seed_plan(db, a)
    run_id, line_id = _create_plan(client, a.headers, forecast_run_id, planning_date, uplift_pct, delay_days)

    viewer = a.sign_in(Role.viewer)
    resp = client.get(f"{API}/recommendation-runs/{run_id}/lines/{line_id}/projection", headers=viewer)
    assert resp.status_code == 200
    body = resp.json()
    assert body["start_available"] == 15
    assert body["lead_time_days"] == 4
    assert body["order_qty"] == 30
    assert body["order_arrival_date"] == "2026-12-05"
    line = client.get(f"{API}/recommendation-runs/{run_id}/lines", headers=viewer).json()[0]
    assert body["first_shortage_date"] == line["expected_shortage_date"] == "2026-12-02"  # the same day the plan was made with
    assert len(body["days"]) == 10
    assert body["days"][0] == {
        "date": "2026-12-01", "demand": "11.0000", "inbound": 0, "stock_without_order": 4, "stock_with_order": 4,
    }
    assert body["days"][2] == {
        "date": "2026-12-03", "demand": "11.0000", "inbound": 10, "stock_without_order": 0, "stock_with_order": 0,
    }
    assert body["days"][4] == {
        "date": "2026-12-05", "demand": "11.0000", "inbound": 0, "stock_without_order": 0, "stock_with_order": 19,
    }

    override = client.post(f"{API}/recommendation-lines/{line_id}/override", headers=a.headers,
                           json={"order_qty": 36, "reason": "Add one extra pack"}).json()
    updated = client.get(f"{API}/recommendation-runs/{override['run']['id']}/lines/{override['line']['id']}/projection",
                         headers=a.headers).json()
    assert updated["order_qty"] == 36
    assert updated["days"][4]["stock_with_order"] == 25
    assert updated["days"][6]["stock_with_order"] == 3


def test_projection_refuses_stale_plan_and_missing_inputs_with_409(db, client, workspace):
    a = workspace("a")
    forecast_run_id, planning_date, uplift_pct, delay_days = _seed_plan(db, a)
    run_id, line_id = _create_plan(client, a.headers, forecast_run_id, planning_date, uplift_pct, delay_days)

    # Another committed import changes data_revision.
    db.add(ImportBatch(
        tenant_id=a.tenant_id, kind="inventory", checksum="b" * 64, status=ImportBatchStatus.committed,
        rows_total=1, rows_valid=1,
    ))
    db.commit()
    stale = client.get(f"{API}/recommendation-runs/{run_id}/lines/{line_id}/projection", headers=a.headers)
    assert stale.status_code == 409
    assert stale.json()["detail"].count(".") == 1

    # Missing supplier terms (no lead_time_days stored in reasons) returns 409.
    b = workspace("b")
    f_b, p_b, u_b, d_b = _seed_plan(db, b, with_supplier=False)
    run_b, line_b = _create_plan(client, b.headers, f_b, p_b, u_b, d_b)
    no_supplier = client.get(f"{API}/recommendation-runs/{run_b}/lines/{line_b}/projection", headers=b.headers)
    assert no_supplier.status_code == 409
    assert no_supplier.json()["detail"].count(".") == 1

    # Missing forecast points for the planning window returns 409.
    c = workspace("c")
    extra_sku = Sku(tenant_id=c.tenant_id, code="SKU-2", name="Two", category="General", unit="unit")
    db.add(extra_sku)
    db.flush()
    f_c, p_c, u_c, d_c = _seed_plan(db, c)
    run_c, line_c = _create_plan(client, c.headers, f_c, p_c, u_c, d_c)
    db.execute(delete(ForecastPoint).where(ForecastPoint.run_id == f_c, ForecastPoint.date == date(2026, 12, 5)))
    db.commit()
    no_points = client.get(f"{API}/recommendation-runs/{run_c}/lines/{line_c}/projection", headers=c.headers)
    assert no_points.status_code == 409
    assert no_points.json()["detail"].count(".") == 1


def test_projection_is_tenant_isolated(db, client, workspace):
    a, b = workspace("a"), workspace("b")
    f_a, p_a, u_a, d_a = _seed_plan(db, a)
    run_a, line_a = _create_plan(client, a.headers, f_a, p_a, u_a, d_a)
    f_b, p_b, u_b, d_b = _seed_plan(db, b)
    run_b, line_b = _create_plan(client, b.headers, f_b, p_b, u_b, d_b)

    assert client.get(f"{API}/recommendation-runs/{run_a}/lines/{line_a}/projection", headers=b.headers).status_code == 404
    assert client.get(f"{API}/recommendation-runs/{run_a}/lines/{line_b}/projection", headers=a.headers).status_code == 404
    assert db.scalar(select(RecommendationLine.run_id).where(RecommendationLine.id == line_b)) == run_b


def test_a_percentage_adds_no_unit_by_rounding(db, client, workspace):
    """12.5 a day plus 10% for 4 days is exactly 55. As a float it is a little more, which used to order one unit too many."""
    a = workspace("a")
    forecast_run_id, planning_date, uplift_pct, _ = _seed_plan(db, a, daily_p50="12.500", delay_days=0)
    run_id, _ = _create_plan(client, a.headers, forecast_run_id, planning_date, uplift_pct, 0)
    line = client.get(f"{API}/recommendation-runs/{run_id}/lines", headers=a.headers).json()[0]
    assert (line["position"], line["need_units"]) == (25, 30)


def test_projection_names_the_last_day_the_plan_looks_at(db, client, workspace):
    """The forecast can run on after that day, so the chart may show a shortage that the plan does not."""
    a = workspace("a")
    run_id, line_id = _create_plan(client, a.headers, *_seed_plan(db, a, on_hand=75))
    body = client.get(f"{API}/recommendation-runs/{run_id}/lines/{line_id}/projection", headers=a.headers).json()
    line = client.get(f"{API}/recommendation-runs/{run_id}/lines", headers=a.headers).json()[0]
    assert line["expected_shortage_date"] is None
    assert body["protection_end"] == "2026-12-05" < body["first_shortage_date"] <= body["forecast_end"]
