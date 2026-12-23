"""The whole path against a real database: sign in, upload, read, correct, re-check."""

import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import text

from app.services import storage
from tests.conftest import correct, detail, drain, field, ready, upload

pytestmark = pytest.mark.usefixtures("clean")


# --- the main workflow -----------------------------------------------------------------------

def test_upload_read_correct_recheck(sign_in):
    reviewer = sign_in("reviewer")
    document = ready(reviewer, "02-wrong-total.pdf")
    assert document["state"] == "needs_review"
    assert [i["code"] for i in document["issues"]] == ["TOTAL_MISMATCH"]
    total = field(document, "grand_total")
    assert (total["raw"], total["value"], total["page"], total["evidence"]) == ("1,188.00", "1188.00", 0, "box")

    after = correct(reviewer, document, "grand_total", "1,180.00", "Supplier confirmed the typo").json()
    assert after["state"] == "ready_for_review" and after["issues"] == []
    total = field(after, "grand_total")
    assert total["value"] == "1180.00" and total["status"] == "corrected"
    assert total["raw"] == "1,188.00" and total["read_value"] == "1188.00"  # the original reading is kept

    events = reviewer.get(f"/api/v1/documents/{document['id']}/history").json()["events"]
    assert [e["action"] for e in events] == ["document.checked", "field.corrected", "document.checked", "document.read",
                                            "document.uploaded"]
    assert events[1]["actor"] == "alpha reviewer"
    assert events[1]["details"] | {"reason": "Supplier confirmed the typo", "old": "1188.00", "new": "1180.00"} == events[1]["details"]


@pytest.mark.ocr
def test_scan_goes_through_the_same_path(sign_in):
    document = ready(sign_in("reviewer"), "03-scanned.pdf")
    assert document["state"] == "ready_for_review"
    assert document["pages"][0]["text_source"] == "ocr" and "PP-OCRv6" in document["run"]["engines"]["ocr"]
    assert field(document, "grand_total")["value"] == "163063.40"
    assert field(document, "grand_total")["engine_score"] > 0.8


def test_missing_value_can_be_filled_in(sign_in):
    reviewer = sign_in("reviewer")
    document = ready(reviewer, "07-missing-date.pdf")
    assert field(document, "invoice_date")["evidence"] == "none"
    assert correct(reviewer, document, "invoice_date", "12/12/2026").json()["state"] == "ready_for_review"


def test_an_unknown_type_waits_for_a_person(sign_in, tmp_path):
    from PIL import Image

    Image.new("L", (600, 800), 255).save(tmp_path / "blank.png")
    reply = upload(sign_in("reviewer"), "blank.png", (tmp_path / "blank.png").read_bytes())
    drain()
    document = detail(sign_in("reviewer"), reply.json()["id"])
    assert document["state"] == "needs_review" and document["fields"] == []
    assert [i["code"] for i in document["issues"]] == ["UNKNOWN_DOCUMENT_TYPE"]


# --- corrections -----------------------------------------------------------------------------

def test_bad_corrections_are_refused(sign_in):
    reviewer = sign_in("reviewer")
    document = ready(reviewer, "02-wrong-total.pdf")
    assert correct(reviewer, document, "grand_total", "about 1180").json()["error"]["code"] == "INVALID_VALUE"
    assert correct(reviewer, document, "grand_total", "1180", reason=" ").status_code == 422
    assert correct(reviewer, document, "grand_total", "1180").status_code == 200
    stale = correct(reviewer, document, "grand_total", "1190")
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "VERSION_CONFLICT"


def test_two_people_saving_at_once(sign_in):
    reviewer = sign_in("reviewer")
    document = ready(reviewer, "02-wrong-total.pdf")
    with ThreadPoolExecutor(2) as pool:
        replies = list(pool.map(lambda v: correct(reviewer, document, "grand_total", v).status_code, ["1180", "1181"]))
    assert sorted(replies) == [200, 409]


@pytest.mark.parametrize("role", ["uploader", "approver", "auditor"])
def test_only_reviewers_correct(sign_in, role):
    document = ready(sign_in("reviewer"), "02-wrong-total.pdf")
    assert correct(sign_in(role), document, "grand_total", "1180").status_code == 403


def test_auditor_and_approver_cannot_upload(sign_in):
    assert upload(sign_in("auditor"), "01-correct-total.pdf").status_code == 403
    assert upload(sign_in("approver"), "01-correct-total.pdf").status_code == 403


# --- duplicates ------------------------------------------------------------------------------

def test_same_file_twice(sign_in):
    client = sign_in("uploader")
    first = ready(client, "01-correct-total.pdf")
    second = ready(client, "01-correct-total.pdf")
    assert first["state"] == "ready_for_review"
    [issue] = second["issues"]
    assert issue["code"] == "DUPLICATE_FILE" and issue["details"]["document_id"] == first["id"]


def test_same_invoice_in_a_different_file(sign_in):
    reviewer = sign_in("reviewer")
    ready(reviewer, "01-correct-total.pdf")
    document = ready(reviewer, "02-wrong-total.pdf")
    after = correct(reviewer, document, "invoice_number", "KF 1001").json()
    assert "DUPLICATE_INVOICE" in [i["code"] for i in after["issues"]]


def test_other_workspaces_do_not_count_as_duplicates(sign_in):
    ready(sign_in("uploader"), "01-correct-total.pdf")
    assert ready(sign_in("uploader", "beta"), "01-correct-total.pdf")["issues"] == []


# --- workspace separation --------------------------------------------------------------------

def test_another_workspace_sees_nothing(sign_in):
    document = ready(sign_in("reviewer"), "02-wrong-total.pdf")
    outsider = sign_in("reviewer", "beta")
    url = f"/api/v1/documents/{document['id']}"
    for reply in (outsider.get(url), outsider.get(f"{url}/pages/0/image"), outsider.get(f"{url}/history"),
                  outsider.post(f"{url}/validate"), outsider.post(f"{url}/process"),
                  correct(outsider, document, "grand_total", "1180")):
        assert reply.status_code == 404
    listing = outsider.get("/api/v1/documents").json()
    assert listing["documents"] == [] and set(listing["counts"].values()) == {0}


def test_storage_refuses_paths_outside_the_workspace():
    mine, other = uuid.uuid4(), uuid.uuid4()
    for key in (f"{other}/x/original", f"{mine}/../{other}/x", "../../secrets"):
        with pytest.raises(PermissionError):
            storage.path_for(mine, key)


def test_database_refuses_a_child_row_in_another_workspace(sign_in, owner_engine):
    document = ready(sign_in("reviewer"), "01-correct-total.pdf")
    with owner_engine.connect() as db, pytest.raises(Exception, match="violates foreign key"):
        db.execute(text("INSERT INTO processing_job (id, tenant_id, document_id, state, attempts) SELECT gen_random_uuid(), "
                        "id, :d, 'queued', 0 FROM tenant WHERE slug = 'beta'"), {"d": document["id"]})
