from __future__ import annotations

import io
import json
import zipfile
from datetime import UTC, date, datetime

import pytest
from openpyxl import Workbook
from sqlalchemy import func, select, text

from app.models import (
    AuditEvent, DemandObservation, ImportBatch, InventorySnapshot, Location, PoLine, Role, Sku, SupplierItem, Tenant, ValidationError,
)
from app.services import ingest
from app.services.ingest import current_dataset_version
from app.services.seed import create_demo_users, load_tenant
from app.synth import generate, write_to_files

SALES = "date,sku_code,location_code,quantity_sold,stockout_flag,promotion,unit_price\n"
GOOD = SALES + "2026-09-01,SKU-1,WH-1,12,false,false,45.00\n2026-09-02,SKU-1,WH-1,0,true,false,\n"


def upload(client, headers, text: str | bytes, kind="sales", name="sales.csv"):
    data = text.encode() if isinstance(text, str) else text
    return client.post("/api/v1/imports", headers=headers, data={"kind": kind}, files={"file": (name, data)})


def count(db, model) -> int:
    db.expire_all()
    return db.scalar(select(func.count()).select_from(model))


def test_nothing_is_written_until_commit_and_commit_is_idempotent(db, client, workspace):
    headers = workspace("a").headers
    body = upload(client, headers, GOOD).json()
    assert (body["status"], body["rows_valid"], body["rows_rejected"]) == ("validated", 2, 0)
    assert count(db, DemandObservation) == 0
    first = client.post(f"/api/v1/imports/{body['id']}/commit", headers=headers)
    second = client.post(f"/api/v1/imports/{body['id']}/commit", headers=headers)
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert first.json()["status"] == "committed"
    assert count(db, DemandObservation) == 2
    assert db.scalar(select(ImportBatch)).payload is None
    assert [a.action for a in db.scalars(select(AuditEvent).order_by(AuditEvent.id))] == ["import.staged", "import.committed"]


def test_uploading_a_committed_file_again_returns_the_same_batch(db, client, workspace):
    headers = workspace("a").headers
    first = upload(client, headers, GOOD).json()
    client.post(f"/api/v1/imports/{first['id']}/commit", headers=headers)
    again = upload(client, headers, GOOD).json()
    assert (again["id"], again["status"]) == (first["id"], "committed")
    assert count(db, ImportBatch) == 1


def test_an_older_file_can_be_imported_again_to_undo_a_later_one(db, client, workspace):
    headers = workspace("a").headers

    def load(name: str) -> dict:
        body = upload(client, headers, f"sku_code,name,category,unit\nSKU-1,{name},Food,each\n", kind="skus").json()
        answer = client.post(f"/api/v1/imports/{body['id']}/commit", headers=headers)
        assert answer.status_code == 200, (body, answer.text)
        return answer.json()

    first, second, third = load("Old name"), load("New name"), load("Old name")
    assert len({first["id"], second["id"], third["id"]}) == 3
    db.expire_all()
    assert db.scalar(select(Sku.name).where(Sku.code == "SKU-1")) == "Old name"
    assert load("Old name") == third  # the newest one again changes nothing


def test_a_file_with_other_column_names_needs_a_confirmed_choice(db, client, workspace):
    headers = workspace("a").headers
    text = "Item Code;Units Sold;Store;Sales Date;Out of stock;Promo;Retail Price;Cashier\nSKU-1;12;WH-1;2026-09-01;false;false;4.50;Ann, Bo\n"

    def post(path="", **data):
        return client.post(f"/api/v1/imports{path}", headers=headers, data={"kind": "sales", **data}, files={"file": ("till.csv", text.encode())})

    found = post("/columns").json()
    assert not found["matches"] and "Cashier" in found["headers"] and count(db, ImportBatch) == 0
    choice = {c["name"]: c["suggestion"] for c in found["columns"]}
    assert choice == {"date": "Sales Date", "sku_code": "Item Code", "location_code": "Store", "quantity_sold": "Units Sold",
                      "stockout_flag": "Out of stock", "promotion": "Promo", "unit_price": "Retail Price"}
    assert post().json()["status"] == "rejected"  # without a choice nothing is assumed
    batch = post(mapping=json.dumps(choice)).json()
    assert (batch["status"], batch["rows_valid"]) == ("validated", 1)
    assert batch["warnings"][-1] == "Columns not used: Cashier."
    client.post(f"/api/v1/imports/{batch['id']}/commit", headers=headers)
    db.expire_all()
    assert db.scalar(select(DemandObservation.quantity)) == 12
    for bad in ("[]", "{", '{"date": 1}', '{"date": "Sales Date"}', json.dumps({**choice, "salary": "Cashier"}), json.dumps({**choice, "date": "Store"})):
        assert post(mapping=bad).status_code == 422, bad


def test_columns_of_a_large_file_can_be_compared(client, workspace):
    """Only file uploads may be larger than the limit for JSON requests, and both upload routes need that."""
    answer = client.post("/api/v1/imports/columns", headers=workspace("a").headers, data={"kind": "sales"},
                         files={"file": ("sales.csv", b"Item Code;Sales Date\n" + b"SKU-1;2026-09-01\n" * 10_000)})
    assert answer.status_code == 200 and not answer.json()["matches"]


def test_optional_columns_are_written_and_never_erased_by_a_file_without_them(db, client, workspace):
    headers = workspace("a").headers

    def load(kind: str, text: str) -> None:
        batch = upload(client, headers, text, kind=kind).json()
        assert client.post(f"/api/v1/imports/{batch['id']}/commit", headers=headers).json()["rows_valid"] == 1, batch
        db.expire_all()

    terms = "supplier_code,sku_code,lead_time_days,min_order_qty,pack_qty,unit_cost,currency"
    load("supplier_items", f"{terms},capacity_qty\nS,SKU-1,3,0,1,2.00,INR,40\n")
    load("supplier_items", f"{terms}\nS,SKU-1,4,0,1,2.00,INR\n")
    item = db.scalar(select(SupplierItem))
    assert (item.lead_time_days, item.capacity_qty) == (4, 40)
    load("supplier_items", f"{terms},capacity_qty\nS,SKU-1,4,0,1,2.00,INR,\n")  # an empty cell says: no limit
    assert db.scalar(select(SupplierItem.capacity_qty)) is None
    load("inventory", "as_of,sku_code,location_code,on_hand,reserved,unusable\n2026-09-01,SKU-1,WH-1,9,1,2\n")
    assert db.scalar(select(InventorySnapshot.unusable)) == 2


def test_a_stock_count_keeps_its_day_in_any_database_time_zone(db, workspace):
    a = workspace("a")
    db.execute(text("SET LOCAL TIME ZONE 'Asia/Kolkata'"))
    batch = ingest.stage(db, a.tenant_id, "inventory", "stock.csv",
                         "as_of,sku_code,location_code,on_hand,reserved\n2026-01-05,SKU-1,WH-1,5,0\n", None, date(2026, 2, 1))
    ingest.commit(db, batch.id, a.tenant_id, None, date(2026, 2, 1))
    assert db.scalar(select(InventorySnapshot.as_of)).astimezone(UTC) == datetime(2026, 1, 5, tzinfo=UTC)


def test_bad_rows_are_reported_and_only_good_rows_commit(db, client, workspace):
    headers = workspace("a").headers
    bad = GOOD + "2026-09-03,SKU-1,WH-1,four,false,false,1.00\n2026-09-04,NOPE,WH-1,1,false,false,1.00\n2026-09-05,SKU-1,WH-1,=5,false,false,1.00\n"
    body = upload(client, headers, bad).json()
    assert (body["rows_valid"], body["rows_rejected"]) == (2, 3)
    page = client.get(f"/api/v1/imports/{body['id']}/validation?limit=2&offset=1", headers=headers).json()
    assert page["total"] == 3
    assert [(e["row"], e["code"]) for e in page["items"]] == [(5, "unknown_sku"), (6, "formula_injection")]
    client.post(f"/api/v1/imports/{body['id']}/commit", headers=headers)
    assert count(db, DemandObservation) == 2


def test_a_rejected_file_is_checked_again_after_its_sku_arrives(db, client, workspace):
    headers = workspace("a").headers
    text = SALES + "2026-09-01,SKU-2,WH-1,1,false,false,1.00\n"
    first = upload(client, headers, text).json()
    assert first["status"] == "rejected"
    assert client.post(f"/api/v1/imports/{first['id']}/commit", headers=headers).status_code == 409
    skus = upload(client, headers, "sku_code,name,category,unit\nSKU-2,Two,Cat,unit\n", "skus", "skus.csv").json()
    client.post(f"/api/v1/imports/{skus['id']}/commit", headers=headers)
    again = upload(client, headers, text).json()
    assert (again["id"], again["status"]) == (first["id"], "validated")
    assert count(db, ValidationError) == 0


def test_a_correction_updates_the_row_and_the_dataset_version(db, client, workspace):
    space = workspace("a")
    tenant_id, headers = space.tenant_id, space.headers
    versions = []
    for quantity in (5, 7):
        batch = upload(client, headers, SALES + f"2026-09-01,SKU-1,WH-1,{quantity},false,false,1.00\n").json()
        client.post(f"/api/v1/imports/{batch['id']}/commit", headers=headers)
        db.expire_all()
        versions.append(current_dataset_version(db, tenant_id).checksum)
        assert current_dataset_version(db, tenant_id).checksum == versions[-1]
        db.commit()
    row = db.scalars(select(DemandObservation)).one()
    assert (row.quantity, row.batch_id) == (7, batch["id"])
    assert versions[0] != versions[1]


def test_tenants_and_roles_are_kept_apart(db, client, workspace):
    mine = workspace("a").headers
    other = workspace("b").headers
    viewer = workspace("c", Role.viewer).headers
    batch = upload(client, mine, GOOD).json()["id"]
    assert client.get(f"/api/v1/imports/{batch}/validation", headers=other).status_code == 404
    assert client.post(f"/api/v1/imports/{batch}/commit", headers=other).status_code == 404
    assert client.get("/api/v1/imports", headers=other).json() == []
    assert upload(client, viewer, GOOD).status_code == 403
    assert client.get("/api/v1/imports").status_code == 401


def test_excel_upload_and_refused_files(db, client, workspace, monkeypatch):
    headers = workspace("a").headers
    book = Workbook()
    book.active.append(["sku_code", "name", "category", "unit"])
    book.active.append(["SKU-9", "Nine", "Cat", "unit"])
    buffer = io.BytesIO()
    book.save(buffer)
    assert upload(client, headers, buffer.getvalue(), "skus", "skus.xlsx").json()["rows_valid"] == 1

    macro = io.BytesIO(buffer.getvalue())
    with zipfile.ZipFile(macro, "a") as archive:
        archive.writestr("xl/vbaProject.bin", b"x")
    assert upload(client, headers, macro.getvalue(), "skus", "skus.xlsx").status_code == 400
    assert upload(client, headers, b"\xff\xfe\x00", "skus").status_code == 400
    assert upload(client, headers, GOOD, name="sales.pdf").status_code == 415
    assert upload(client, headers, GOOD, kind="payroll").status_code == 422
    monkeypatch.setattr("app.api.imports.MAX_UPLOAD_BYTES", 10)
    assert upload(client, headers, GOOD).status_code == 413


def test_templates_match_what_the_validator_accepts(db, client, workspace):
    headers = workspace("a").headers
    response = client.get("/api/v1/imports/templates/sales.csv", headers=headers)
    assert response.text == SALES
    assert client.get("/api/v1/imports/templates/payroll.csv", headers=headers).status_code == 404


def test_demo_loader_loads_both_workspaces_once(db, tmp_path):
    data = generate(seed=3, days=60, skus=4)
    write_to_files(data, tmp_path, 3, 60, 4)
    today = date(2026, 12, 23)
    for slug, files in data.items():
        first = load_tenant(db, slug, slug, tmp_path / slug, today=today)
        assert {k: v["loaded"] for k, v in first.items()} == {k: len(files[f"{k}.csv"]) for k in first}
    rows = {m: count(db, m) for m in (DemandObservation, SupplierItem, PoLine, Sku)}
    for slug in data:
        again = load_tenant(db, slug, slug, tmp_path / slug, today=today)
        assert {v["status"] for v in again.values()} == {"already loaded"}
    assert rows == {m: count(db, m) for m in rows}
    with pytest.raises(ValueError):
        create_demo_users(db, db.scalars(select(Tenant)).first(), "")


def test_waiting_uploads_cannot_fill_the_disk(db, client, workspace):
    headers = workspace("a").headers
    refused = upload(client, headers, SALES + "2026-09-01,NOPE,WH-1,1,false,false,1.00\n").json()["id"]
    ids = [upload(client, headers, SALES + f"2026-09-01,SKU-1,WH-1,{i},false,false,1.00\n").json()["id"] for i in range(ingest.MAX_WAITING + 2)]
    db.expire_all()
    kept = db.scalars(select(ImportBatch.id).where(ImportBatch.payload.is_not(None)).order_by(ImportBatch.id)).all()
    assert refused not in kept and kept == ids[2:]
    dropped = client.post(f"/api/v1/imports/{ids[0]}/commit", headers=headers)
    assert dropped.status_code == 409 and "Upload it again" in dropped.json()["detail"]
    assert client.post(f"/api/v1/imports/{ids[-1]}/commit", headers=headers).status_code == 200


def test_today_follows_the_time_zone_of_the_workspace(db, workspace):
    a = workspace("a")
    days = set()
    for zone in ("Pacific/Kiritimati", "Etc/GMT+12", "not/a-zone"):  # the first two are always on different dates
        db.get(Tenant, a.tenant_id).timezone = zone
        db.flush()
        days.add((zone, ingest.local_today(db, a.tenant_id)))
    by_zone = dict(days)
    assert by_zone["Pacific/Kiritimati"] > by_zone["Etc/GMT+12"]
    db.rollback()


def committed(client, headers, batch, **body):
    answer = client.post(f"/api/v1/imports/{batch['id']}/commit", headers=headers, json=body or None)
    assert answer.status_code == 200, answer.text
    return answer.json()


def test_refused_rows_can_be_imported_once_their_sku_is_known(db, client, workspace):
    headers = workspace("a").headers
    text_ = GOOD + "2026-09-02,SKU-2,WH-1,7,false,false,\n"
    first = committed(client, headers, upload(client, headers, text_).json())
    assert (first["rows_valid"], first["rows_rejected"]) == (2, 1)
    committed(client, headers, upload(client, headers, "sku_code,name,category,unit\nSKU-2,Two,Food,each\n", kind="skus").json())
    again = upload(client, headers, text_).json()
    assert (again["status"], again["rows_valid"], again["rows_rejected"]) == ("validated", 3, 0)
    committed(client, headers, again)
    assert count(db, DemandObservation) == 3
    assert upload(client, headers, text_).json()["id"] == again["id"]  # now it would change nothing


def test_problems_solved_between_check_and_import_are_no_longer_listed(client, workspace):
    headers = workspace("a").headers
    waiting = upload(client, headers, GOOD + "2026-09-02,SKU-2,WH-1,7,false,false,\n").json()
    committed(client, headers, upload(client, headers, "sku_code,name,category,unit\nSKU-2,Two,Food,each\n", kind="skus").json())
    assert committed(client, headers, waiting)["rows_rejected"] == 0
    assert client.get(f"/api/v1/imports/{waiting['id']}/validation", headers=headers).json()["total"] == 0


def test_days_without_a_row_become_zero_only_when_the_person_says_so(db, client, workspace):
    a = workspace("a")
    db.add_all([Sku(tenant_id=a.tenant_id, code="SKU-2", name="Two", unit="unit"), Location(tenant_id=a.tenant_id, code="WH-2", name="Other")])
    db.commit()
    old = "date,sku_code,location_code,quantity_sold\n2026-08-30,SKU-2,WH-1,9\n2026-08-30,SKU-1,WH-2,9\n"
    assert committed(client, a.headers, upload(client, a.headers, old).json())["missing_days"] == 0

    # SKU-1 has 2 of 4 days. SKU-2 was sold at this location before and has none. WH-2 is not in the file at all.
    text_ = "date,sku_code,location_code,quantity_sold\n2026-09-01,SKU-1,WH-1,5\n2026-09-04,SKU-1,WH-1,6\n"
    batch = upload(client, a.headers, text_).json()
    assert batch["missing_days"] == 6 and "out of stock" in batch["warnings"][0]
    assert committed(client, a.headers, batch)["missing_days"] == 6
    assert count(db, DemandObservation) == 4  # unknown days stay unknown

    again = upload(client, a.headers, text_).json()  # the same file again, to answer the question differently
    assert again["id"] != batch["id"]
    done = committed(client, a.headers, again, days_without_row="no_sale")
    assert done["missing_days"] == 0 and "6 days without a row" in done["warnings"][-1]
    db.expire_all()
    rows = db.execute(select(Sku.code, DemandObservation.date, DemandObservation.quantity).join(Sku, Sku.id == DemandObservation.sku_id)
                      .where(DemandObservation.date > date(2026, 8, 31)).order_by(Sku.code, DemandObservation.date)).all()
    assert [(code, day.day, int(quantity)) for code, day, quantity in rows] == [
        ("SKU-1", 1, 5), ("SKU-1", 2, 0), ("SKU-1", 3, 0), ("SKU-1", 4, 6), ("SKU-2", 1, 0), ("SKU-2", 2, 0), ("SKU-2", 3, 0), ("SKU-2", 4, 0)]
    assert upload(client, a.headers, text_).json()["id"] == again["id"]
    assert db.scalars(select(AuditEvent).order_by(AuditEvent.id.desc())).first().detail["filled_days"] == 6


def test_a_file_that_would_add_too_many_days_is_refused(db, client, workspace, monkeypatch):
    headers = workspace("a").headers
    monkeypatch.setattr(ingest, "MAX_FILLED", 10)
    batch = upload(client, headers, "date,sku_code,location_code,quantity_sold\n2026-08-01,SKU-1,WH-1,5\n2026-09-04,SKU-1,WH-1,6\n").json()
    answer = client.post(f"/api/v1/imports/{batch['id']}/commit", headers=headers, json={"days_without_row": "no_sale"})
    assert answer.status_code == 409 and "Split it" in answer.json()["detail"]
    assert count(db, DemandObservation) == 0


def test_a_sales_file_without_optional_columns_keeps_what_is_stored(db, client, workspace):
    headers = workspace("a").headers
    committed(client, headers, upload(client, headers, SALES + "2026-09-01,SKU-1,WH-1,1,true,true,9.00\n").json())
    committed(client, headers, upload(client, headers, "date,sku_code,location_code,quantity_sold\n2026-09-01,SKU-1,WH-1,2\n").json())
    db.expire_all()
    row = db.scalar(select(DemandObservation))
    assert (int(row.quantity), row.stockout_flag, row.promotion, int(row.unit_price)) == (2, True, True, 9)


@pytest.mark.parametrize("refused", ["2026-09-02,SKU-1,WH-1,3\n2026-09-02,SKU-1,WH-1,x\n", "2026-09-02,SKU-1,WH-1,many\n", "2026-09-02,SKU-1,WH-1\n"])
def test_a_day_whose_row_was_refused_is_never_stored_as_zero(db, client, workspace, refused):
    """That day had a sale. The file only does not say how much."""
    headers = workspace("a").headers
    text_ = f"date,sku_code,location_code,quantity_sold\n2026-09-01,SKU-1,WH-1,5\n{refused}2026-09-04,SKU-1,WH-1,6\n"
    batch = upload(client, headers, text_).json()
    answer = client.post(f"/api/v1/imports/{batch['id']}/commit", headers=headers, json={"days_without_row": "no_sale"})
    assert answer.status_code == 409 and "do not know" in answer.json()["detail"]
    assert count(db, DemandObservation) == 0
    committed(client, headers, batch, days_without_row="unknown")
    assert count(db, DemandObservation) == 2


def test_an_export_by_invoice_is_stored_as_one_total_per_day(db, client, workspace):
    headers = workspace("a").headers
    text_ = "date,sku_code,location_code,quantity_sold\n" + "".join(f"2026-09-01,SKU-1,WH-1,{q}\n" for q in (5, 2, -3))
    batch = upload(client, headers, text_).json()
    assert (batch["rows_total"], batch["rows_valid"], batch["rows_rejected"]) == (3, 3, 0)
    assert any("added up" in w for w in batch["warnings"]) and any("returns" in w for w in batch["warnings"])
    committed(client, headers, batch)
    assert db.scalars(select(DemandObservation.quantity)).all() == [7]


def test_rows_of_unknown_skus_do_not_stop_that_answer(db, client, workspace):
    headers = workspace("a").headers
    text_ = "date,sku_code,location_code,quantity_sold\n2026-09-01,SKU-1,WH-1,5\n2026-09-02,SKU-9,WH-1,5\n2026-09-03,SKU-1,WH-1,6\n"
    committed(client, headers, upload(client, headers, text_).json(), days_without_row="no_sale")
    assert count(db, DemandObservation) == 3
