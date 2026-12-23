"""Changing the type and the lines by hand, freight bills, deleting old files, and the figures page."""

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models import Document, Tenant, TextSpan
from app.services import storage
from app.services.retention import delete_content, due
from tests.conftest import correct, detail, drain, field, ready, upload
from tests.deciding import act, good, history, order_and_goods

pytestmark = pytest.mark.usefixtures("clean")
WHY = "Checked against the page"


def codes(document):
    return sorted(i["code"] for i in document["issues"] if i["severity"] == "blocking")


def set_type(client, document, kind):
    reply = act(client, document, "type", document_type=kind)
    if reply.status_code != 200:
        return reply
    drain()
    return detail(client, document["id"])


# --- type ------------------------------------------------------------------------------------

def test_an_unknown_document_is_read_again_with_the_chosen_type(sign_in):
    reviewer = sign_in("reviewer")
    document = ready(reviewer, "75-bill-for-work.pdf")
    assert codes(document) == ["UNKNOWN_DOCUMENT_TYPE"] and document["fields"] == []
    after = set_type(reviewer, document, "invoice")
    assert after["document_type"] == "invoice" and field(after, "invoice_number")["value"] == "GM-118"
    assert "type.chosen" in history(reviewer, document)


def test_choosing_a_type_is_refused_when_it_should_be(sign_in):
    reviewer = sign_in("reviewer")
    document = ready(reviewer, "01-correct-total.pdf")
    assert act(reviewer, document, "type", document_type="poem").json()["error"]["code"] == "UNKNOWN_TYPE"
    assert act(sign_in("uploader"), document, "type", document_type="invoice").status_code == 403
    assert act(sign_in("reviewer", "beta"), document, "type", document_type="invoice").status_code == 404
    sent = good(reviewer, document, "submit")
    assert act(reviewer, sent, "type", document_type="purchase_order").status_code == 409


def test_an_order_that_is_no_order_stops_counting(sign_in):
    reviewer = sign_in("reviewer", "gamma")
    order = ready(reviewer, "10-purchase-order.pdf")
    assert reviewer.get("/api/v1/orders").json()["total"] == 1
    set_type(reviewer, order, "invoice")
    assert reviewer.get("/api/v1/orders").json()["total"] == 0
    set_type(reviewer, detail(reviewer, order["id"]), "purchase_order")
    assert reviewer.get("/api/v1/orders").json()["total"] == 1


# --- lines -----------------------------------------------------------------------------------

def change_lines(client, document, path, reason=WHY):
    return client.post(f"/api/v1/documents/{document['id']}/lines{path}", json={"reason": reason, "expected_version": document["version"]})


def fill(client, document, row, **values):
    for key, value in values.items():
        cell = next(line for line in document["lines"] if line["row"] == row)["cells"][key]
        reply = client.patch(f"/api/v1/documents/{document['id']}/fields/{cell['id']}",
                             json={"value": value, "reason": WHY, "expected_version": document["version"]})
        assert reply.status_code == 200, reply.text
        document = reply.json()
    return document


def test_remove_a_line_and_add_it_again(sign_in):
    reviewer = sign_in("reviewer")
    document = ready(reviewer, "01-correct-total.pdf")
    last = document["lines"][-1]
    gone = change_lines(reviewer, document, f"/{last['row']}/remove").json()
    assert len(gone["lines"]) == len(document["lines"]) - 1 and codes(gone) == ["NO_LINE_ITEMS"]
    old = last["cells"]["description"]
    assert reviewer.patch(f"/api/v1/documents/{document['id']}/fields/{old['id']}",
                          json={"value": "x1", "reason": WHY, "expected_version": gone["version"]}).status_code == 404

    added = change_lines(reviewer, gone, "").json()
    row = added["lines"][-1]["row"]
    assert row == last["row"] + 1 and codes(added) == ["LINE_INCOMPLETE"]  # a removed number is not used again
    full = fill(reviewer, added, row, **{k: last["cells"][k]["value"] for k in ("description", "quantity", "unit_price", "line_total")})
    assert full["state"] == "ready_for_review" and codes(full) == []
    assert {"line.added", "line.removed"} <= set(history(reviewer, document))


def test_lines_need_a_reason_a_role_and_the_right_workspace(sign_in):
    reviewer = sign_in("reviewer")
    document = ready(reviewer, "01-correct-total.pdf")
    assert change_lines(reviewer, document, "", reason=" ").status_code == 422
    assert change_lines(sign_in("approver"), document, "").status_code == 403
    assert change_lines(sign_in("reviewer", "beta"), document, "").status_code == 404
    assert change_lines(reviewer, document, "/99/remove").status_code == 404
    assert change_lines(reviewer, {**document, "version": 0}, "").status_code == 409


def test_changing_lines_cancels_an_approval_and_counts_as_own_work(sign_in, owner_engine):
    uploader, reviewer, approver = sign_in("uploader"), sign_in("reviewer"), sign_in("approver")
    document = good(approver, good(reviewer, ready(uploader, "01-correct-total.pdf"), "submit"), "approve")
    changed = change_lines(reviewer, document, "").json()
    assert changed["state"] == "needs_review" and changed["decision"]["status"] == "cancelled"
    with owner_engine.begin() as db:  # the same person now has an approver's role
        db.execute(text("UPDATE membership SET role = 'tenant_admin' WHERE user_id = (SELECT id FROM app_user WHERE email = 'reviewer@alpha.example.test')"))
    try:
        assert "reject" not in detail(reviewer, document["id"])["actions"]
    finally:
        with owner_engine.begin() as db:
            db.execute(text("UPDATE membership SET role = 'reviewer' WHERE user_id = (SELECT id FROM app_user WHERE email = 'reviewer@alpha.example.test')"))


# --- freight bills ---------------------------------------------------------------------------

@pytest.fixture
def freight(sign_in, owner_engine):
    """The beta workspace asks for proof of delivery."""
    with owner_engine.begin() as db:
        db.execute(text("""UPDATE tenant SET settings = settings || '{"shipments": "required"}' WHERE slug = 'beta'"""))
    yield sign_in("reviewer", "beta"), sign_in("approver", "beta")
    with owner_engine.begin() as db:
        db.execute(text("UPDATE tenant SET settings = settings - 'shipments' WHERE slug = 'beta'"))


def test_a_freight_bill_waits_for_its_proof_of_delivery(freight):
    reviewer, approver = freight
    bill = ready(reviewer, "36-freight-bill.pdf")
    assert codes(bill) == ["NO_PROOF_OF_DELIVERY"]
    note = ready(reviewer, "41-delivery-note.pdf")
    assert note["state"] == "ready_for_review" and [d["id"] for d in note["shipment"]["documents"]] == [bill["id"]]
    bill = detail(reviewer, bill["id"])
    assert bill["state"] == "ready_for_review" and [d["id"] for d in bill["shipment"]["documents"]] == [note["id"]]
    assert good(approver, good(reviewer, bill, "submit"), "approve")["state"] == "approved"


def test_a_short_delivery_blocks_the_bill_until_an_approver_accepts_it(freight):
    reviewer, approver = freight
    note, bill = ready(reviewer, "41-delivery-note.pdf"), ready(reviewer, "36-freight-bill.pdf")
    note = detail(reviewer, note["id"])
    short = fill(reviewer, note, 0, delivered="1")
    assert codes(short) == ["DELIVERY_DIFFERENCE"] and codes(detail(reviewer, bill["id"])) == ["DELIVERY_NOT_CLEAR"]
    assert not any(i["acceptable"] for i in short["issues"])  # a reviewer cannot
    accepted = good(approver, short, "accept", code="DELIVERY_DIFFERENCE", row=0, reason="Shortage agreed with the sender")
    assert accepted["state"] == "ready_for_review"
    assert detail(reviewer, bill["id"])["state"] == "ready_for_review"


def test_the_same_shipment_is_not_billed_twice(freight):
    reviewer, _ = freight
    ready(reviewer, "41-delivery-note.pdf")
    first = ready(reviewer, "36-freight-bill.pdf")
    second = ready(reviewer, "37-freight-bill-scanned.pdf")
    second = correct(reviewer, second, "shipment_reference", "SHP-2041").json()
    assert codes(second) == ["SHIPMENT_ALREADY_BILLED"] and detail(reviewer, first["id"])["state"] == "ready_for_review"
    none = correct(reviewer, second, "shipment_reference", "SHP-9999").json()
    assert codes(none) == ["NO_PROOF_OF_DELIVERY"]


def test_other_workspaces_do_not_ask_for_delivery_notes(sign_in):
    bill = ready(sign_in("reviewer"), "36-freight-bill.pdf")
    assert bill["state"] == "ready_for_review" and bill["shipment"] is None


# --- deleting old files ----------------------------------------------------------------------

def test_only_finished_and_old_documents_lose_their_files(sign_in, owner_engine):
    reviewer, approver = sign_in("reviewer"), sign_in("approver")
    kept = ready(reviewer, "01-correct-total.pdf")
    done = good(approver, ready(reviewer, "02-wrong-total.pdf"), "reject", reason="Wrong total")
    with Session(owner_engine, expire_on_commit=False) as db:
        tenant = db.query(Tenant).filter_by(slug="alpha").one()
        assert due(db, tenant, 30) == []
        db.execute(text("UPDATE document SET updated_at = now() - interval '40 days'"))
        [document] = due(db, tenant, 30)
        assert str(document.id) == done["id"]
        folder = storage.path_for(tenant.id, document.storage_key).parent
        assert folder.is_dir()
        delete_content(db, document, 30)
        assert not folder.exists() and db.query(TextSpan).join(Document, Document.current_run_id == TextSpan.run_id).filter(Document.id == document.id).count() == 0
        assert due(db, tenant, 30) == []
    after = detail(reviewer, done["id"])
    assert after["pages"] == [] and after["content_deleted_at"] and field(after, "grand_total")["value"] == "1188.00"
    assert history(reviewer, done)[0] == "content.deleted"
    assert reviewer.get(f"/api/v1/documents/{done['id']}/pages/0/image").status_code == 404
    assert reviewer.get(f"/api/v1/documents/{kept['id']}/pages/0/image").status_code == 200
    opened = good(reviewer, after, "reopen", reason="Second look")
    assert act(reviewer, opened, "type", document_type="purchase_order").json()["error"]["code"] == "FILE_DELETED"


# --- figures ---------------------------------------------------------------------------------

def test_insights_count_only_this_workspace(sign_in):
    reviewer = sign_in("reviewer")
    empty = reviewer.get("/api/v1/insights").json()
    assert empty["documents"] == 0 and empty["problems"] == [] and empty["speed"]["digital"] == {"documents": 0, "p50_ms": None, "p95_ms": None}
    ready(sign_in("reviewer", "beta"), "02-wrong-total.pdf")
    ready(reviewer, "01-correct-total.pdf")
    wrong = ready(reviewer, "02-wrong-total.pdf")
    seen = reviewer.get("/api/v1/insights").json()
    assert (seen["documents"], seen["first_check_failed"]) == (2, 1)
    assert seen["problems"] == [{"code": "TOTAL_MISMATCH", "documents": 1}] and seen["values"]["corrected"] == 0
    correct(reviewer, wrong, "grand_total", "1180")
    seen = reviewer.get("/api/v1/insights").json()
    assert (seen["first_check_failed"], seen["problems"], seen["values"]["corrected"]) == (1, [], 1)
    assert seen["language_model"] is None and seen["speed"]["digital"]["documents"] == 2
