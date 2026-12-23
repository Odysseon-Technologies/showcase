from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pytest
from sqlalchemy import func, select, update

from app.api import forecasts
from app.models import (
    AuditEvent, DemandObservation, ForecastPoint, ImportBatch, ImportBatchStatus, Job, JobStatus, ModelSelection, Role, Sku,
)
from app.services.forecasting_service import load_series
from app.worker import MAX_ATTEMPTS, Worker

START = date(2026, 1, 1)
RUNS = "/api/v1/forecast-runs"


def add_sales(db, space, days=180, sku_id=None, skip=(), stockout=()):
    db.add_all([
        DemandObservation(tenant_id=space.tenant_id, sku_id=sku_id or space.sku_id, location_id=space.location_id, date=START + timedelta(days=i),
                          quantity=10 + (i % 7) * 3 + (i * 7919) % 5, stockout_flag=i in stockout, promotion=False)
        for i in range(days) if i not in skip
    ])
    db.commit()


def wait(client, headers, run_id, timeout=30):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        run = client.get(f"{RUNS}/{run_id}", headers=headers).json()
        if run["status"] not in ("queued", "running"):
            return run
        time.sleep(0.05)
    raise AssertionError(f"still {run['status']}")


@pytest.fixture
def live(db, client):
    with client:  # starts and stops the worker
        yield client


def test_run_produces_points_evaluation_and_audit(db, live, workspace):
    a = workspace("a")
    add_sales(db, a)
    short = Sku(tenant_id=a.tenant_id, code="SKU-NEW", name="New", unit="unit")
    db.add(short)
    db.commit()
    db.add(DemandObservation(tenant_id=a.tenant_id, sku_id=short.id, location_id=a.location_id, date=START + timedelta(days=179),
                             quantity=3, stockout_flag=False, promotion=False))
    db.commit()

    started = live.post(RUNS, headers=a.headers, json={"horizon": 28})
    assert started.status_code == 202
    run = wait(live, a.headers, started.json()["id"])
    assert (run["status"], run["progress"], run["error"]) == ("succeeded", 1.0, None)
    assert run["cutoff"] == "2026-06-29"

    body = live.get(f"{RUNS}/{run['id']}/series", headers=a.headers,
                    params={"sku_id": a.sku_id, "location_id": a.location_id, "history_days": 30}).json()
    assert len(body["history"]) == 30 and body["history"][-1]["date"] == run["cutoff"]
    assert [p["date"] for p in body["forecast"]] == [str(date(2026, 6, 30) + timedelta(days=i)) for i in range(28)]
    for p in body["forecast"]:
        assert 0 <= float(p["p10"]) <= float(p["point"]) <= float(p["p90"])

    report = live.get(f"{RUNS}/{run['id']}/evaluation", headers=a.headers).json()
    assert (report["series_total"], report["series_compared"], report["insufficient_history"]) == (2, 1, 1)
    folds = next(s for s in report["series"] if s["sku_code"] == "SKU-1")["folds"]
    assert folds and all(f["cutoff"] < run["cutoff"] for f in folds)
    for a_row in report["aggregates"]:
        assert float(a_row["value"]) == pytest.approx(float(a_row["numerator"]) / float(a_row["denominator"]), abs=1e-5)
    wapes = {m["model"]: float(m["value"]) for m in report["aggregates"] if m["metric"] == "wape"}
    assert wapes["selected"] <= wapes["seasonal_naive"]
    new = db.scalars(select(ModelSelection).where(ModelSelection.sku_id == short.id)).one()
    assert (new.status, new.model) == ("insufficient_history", None)
    assert db.scalar(select(func.count()).select_from(ForecastPoint).where(ForecastPoint.sku_id == short.id)) == 0
    assert db.scalars(select(AuditEvent.action)).all() == ["forecast.started"]


def test_same_request_reuses_the_run_and_new_data_does_not(db, live, workspace):
    a = workspace("a")
    add_sales(db, a)
    first = live.post(RUNS, headers=a.headers, json={"horizon": 14}).json()["id"]
    wait(live, a.headers, first)
    again = live.post(RUNS, headers=a.headers, json={"horizon": 14})
    assert (again.status_code, again.json()["id"]) == (200, first)
    assert again.json()["is_current"] is True
    db.add(ImportBatch(tenant_id=a.tenant_id, kind="inventory", checksum="y" * 64, status=ImportBatchStatus.committed, rows_total=1, rows_valid=1))
    db.commit()
    assert live.get(f"{RUNS}/{first}", headers=a.headers).json()["is_current"] is True  # stock counts do not change a forecast
    db.add(ImportBatch(tenant_id=a.tenant_id, kind="sales", checksum="x" * 64, status=ImportBatchStatus.committed, rows_total=1, rows_valid=1))
    db.commit()
    assert live.get(f"{RUNS}/{first}", headers=a.headers).json()["is_current"] is False
    other = live.post(RUNS, headers=a.headers, json={"horizon": 14}).json()["id"]
    assert other != first
    wait(live, a.headers, other)
    points = [db.execute(select(ForecastPoint.date, ForecastPoint.p10, ForecastPoint.p50, ForecastPoint.p90)
                         .where(ForecastPoint.run_id == r).order_by(ForecastPoint.date)).all() for r in (first, other)]
    assert points[0] == points[1]  # identical data and settings reproduce the forecast


def test_requests_at_the_same_moment_share_one_run(db, live, workspace, monkeypatch):
    a = workspace("a")
    add_sales(db, a)
    wait(live, a.headers, live.post(RUNS, headers=a.headers, json={"horizon": 14}).json()["id"])  # the data version exists now
    real, meet = forecasts.current_dataset_version, threading.Barrier(2)

    def together(*args):
        """Without a lock both requests get here and go on to look for an equal run at once. With it, one waits outside."""
        version = real(*args)
        try:
            meet.wait(timeout=3)
        except threading.BrokenBarrierError:
            pass
        return version

    monkeypatch.setattr(forecasts, "current_dataset_version", together)
    with ThreadPoolExecutor(2) as pool:
        answers = list(pool.map(lambda _: live.post(RUNS, headers=a.headers, json={"horizon": 28}), range(2)))
    assert sorted(r.status_code for r in answers) == [200, 202]
    assert len({r.json()["id"] for r in answers}) == 1
    wait(live, a.headers, answers[0].json()["id"])


def test_the_future_never_reaches_the_forecast(db, live, workspace):
    a = workspace("a")
    add_sales(db, a, days=150)
    cutoff = str(START + timedelta(days=149))
    before = live.post(RUNS, headers=a.headers, json={"cutoff": cutoff}).json()["id"]
    wait(live, a.headers, before)
    db.add_all([DemandObservation(tenant_id=a.tenant_id, sku_id=a.sku_id, location_id=a.location_id, date=START + timedelta(days=150 + i),
                                  quantity=9999, stockout_flag=False, promotion=False) for i in range(20)])
    db.commit()
    after = live.post(RUNS, headers=a.headers, json={"cutoff": cutoff}).json()["id"]
    assert after != before
    wait(live, a.headers, after)
    values = [db.scalars(select(ForecastPoint.p50).where(ForecastPoint.run_id == r).order_by(ForecastPoint.date)).all() for r in (before, after)]
    assert values[0] == values[1]


def test_a_sudden_jump_in_sales_does_not_fail_the_run(db, live, workspace):
    """The past errors after such a jump give a range beyond the largest number the database can hold."""
    a = workspace("a")
    db.add_all([DemandObservation(tenant_id=a.tenant_id, sku_id=a.sku_id, location_id=a.location_id, date=START + timedelta(days=i),
                                  quantity=0 if i < 56 else 40_000_000, stockout_flag=False, promotion=False) for i in range(84)])
    db.commit()
    run = wait(live, a.headers, live.post(RUNS, headers=a.headers, json={"horizon": 28}).json()["id"])
    assert (run["status"], run["error"]) == ("succeeded", None)


def test_missing_and_stockout_days_are_not_zero(db, workspace):
    a = workspace("a")
    add_sales(db, a, days=6, skip={2}, stockout={4})
    series = load_series(db, a.tenant_id, START + timedelta(days=6))[a.sku_id, a.location_id]
    assert [v is None for v in series.values] == [False, False, True, False, True, False, True]


def test_access_rules_and_refusals(db, client, workspace):
    a, b = workspace("a"), workspace("b")
    assert client.post(RUNS, headers=a.headers, json={}).status_code == 409  # no sales
    add_sales(db, a, days=100)
    assert client.post(RUNS, headers=a.sign_in(Role.viewer), json={}).status_code == 403
    assert client.post(RUNS, headers=a.headers, json={"horizon": 9}).status_code == 422
    assert client.post(RUNS, headers=a.headers, json={"model": "crystal_ball"}).status_code == 422
    assert client.post(RUNS, headers=a.headers, json={"cutoff": "2027-01-01"}).status_code == 422
    run = client.post(RUNS, headers=a.headers, json={}).json()["id"]
    for path in ("", "/evaluation", f"/series?sku_id={a.sku_id}&location_id={a.location_id}"):
        assert client.get(f"{RUNS}/{run}{path}", headers=b.headers).status_code == 404
    assert client.post(f"{RUNS}/{run}/cancel", headers=b.headers).status_code == 404
    assert client.get(RUNS, headers=b.headers).json() == []
    assert client.get(f"{RUNS}/{run}/evaluation", headers=a.headers).status_code == 409  # still queued


@pytest.fixture
def job(db, workspace):
    a = workspace("a")
    row = Job(tenant_id=a.tenant_id, kind="k")
    db.add(row)
    db.commit()
    return row


def final(db, job):
    db.expire_all()
    return job.status, job.attempts, job.error


def test_worker_retries_then_succeeds_or_fails_without_leaking_details(db, job):
    calls = []

    def flaky(_db, _context):
        calls.append(1)
        if len(calls) < 3:
            raise RuntimeError("password=hunter2")

    Worker({"k": flaky}).run(job.id)
    assert final(db, job) == (JobStatus.succeeded, 3, None)
    job.status = JobStatus.queued
    db.commit()

    def broken(_db, _context):
        raise RuntimeError("password=hunter2")

    Worker({"k": broken}).run(job.id)
    assert final(db, job) == (JobStatus.failed, MAX_ATTEMPTS, "Internal error (RuntimeError)")


def test_worker_stops_a_cancelled_job(db, job):
    reached = []

    def slow(_db, context):
        job.cancel_requested = True
        db.commit()
        context.progress(0.5)
        reached.append(1)

    Worker({"k": slow}).run(job.id)
    assert final(db, job)[0] is JobStatus.cancelled
    assert not reached


def test_restart_marks_interrupted_jobs_and_resumes_queued_ones(db, job):
    interrupted = Job(tenant_id=job.tenant_id, kind="k", status=JobStatus.running)
    db.add(interrupted)
    db.commit()
    worker = Worker({"k": lambda _db, _context: None})
    worker.start()
    for _ in range(100):
        if final(db, job)[0] is JobStatus.succeeded:
            break
        time.sleep(0.05)
    worker.stop()
    assert final(db, job)[0] is JobStatus.succeeded
    assert (interrupted.status, interrupted.error) == (JobStatus.failed, "interrupted")


def test_a_full_queue_is_refused(db, client, workspace, monkeypatch):
    a = workspace("a")
    add_sales(db, a, days=100)
    monkeypatch.setattr(forecasts.worker, "submit", lambda _: False)
    assert client.post(RUNS, headers=a.headers, json={}).status_code == 503
    assert db.scalars(select(Job.status)).all() == [JobStatus.failed]


def test_one_workspace_cannot_fill_the_shared_queue(db, client, workspace, monkeypatch):
    a, b = workspace("a"), workspace("b")
    add_sales(db, a, days=100)
    add_sales(db, b, days=100)
    monkeypatch.setattr(forecasts.worker, "submit", lambda _: True)  # accepted, never started
    codes = []
    for _ in range(forecasts.MAX_ACTIVE + 1):
        answer = client.post(RUNS, headers=a.headers, json={})
        codes.append(answer.status_code)
        if answer.status_code == 202:
            client.post(f"{RUNS}/{answer.json()['id']}/cancel", headers=a.headers)
            db.execute(update(Job).values(status=JobStatus.running))  # still busy although cancelled
            db.commit()
    assert codes == [202] * forecasts.MAX_ACTIVE + [429]
    assert client.post(RUNS, headers=b.headers, json={}).status_code == 202
