"""Orders, deliveries and invoices together, through the real API, worker and database."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import text

from tests.conftest import correct, detail, field, ready
from tests.orders import ORDERS, RECEIPTS, codes, order, reviewer, send_list  # noqa: F401

pytestmark = pytest.mark.usefixtures("clean")


# --- the example from the brief, step by step --------------------------------------------------

def test_deliveries_arrive_one_by_one(reviewer):
    """100 ordered, 30 billed before. The invoice asks for 60 while deliveries come in."""
    invoice = ready(reviewer, "14-too-many-billed.pdf")
    assert codes(invoice) == ["ORDER_NOT_FOUND"] and invoice["match"] is None

    assert send_list(reviewer, ORDERS).json()["added"] == ["PO-014", "PO-022", "PO-040", "PO-052"]
    invoice = detail(reviewer, invoice["id"])
    assert codes(invoice) == ["NOT_RECEIVED"] and invoice["state"] == "needs_review"

    ready(reviewer, "13-second-delivery.pdf")  # 30 accepted, all of it billed before
    invoice = detail(reviewer, invoice["id"])
    assert codes(invoice) == ["MORE_THAN_RECEIVED"] and invoice["issues"][0]["details"]["too_many"] == "60"

    first = send_list(reviewer, b"supplier,order_number,receipt_number,received_date,item_code,description,accepted,rejected,unit\n"
                                b"Kestrel Fasteners,PO-040,GRN-117,2026-12-10,KF-W12,M12 spring washer box,50,2,BOX\n", "stores.csv")
    assert first.json()["added"] == ["GRN-117"]
    invoice = detail(reviewer, invoice["id"])
    [issue], [line] = invoice["issues"], invoice["match"]["lines"]
    assert issue["message"] == "Line 1 bills 60 BOX, but only 50 can be billed. 80 were accepted and 30 are already billed."
    assert {k: line[k] for k in ("ordered", "accepted", "rejected", "billed_before", "quantity", "left")} == {
        "ordered": "100", "accepted": "80", "rejected": "2", "billed_before": "30", "quantity": "60", "left": "50"}
    assert [r["reference"] for r in invoice["match"]["receipts"]] == ["GRN-117", "GRN-121"]

    # The history says which document changed the answer.
    events = reviewer.get(f"/api/v1/documents/{invoice['id']}/history").json()["events"]
    assert [e["details"].get("because") for e in events if e["action"] == "document.checked"] == [
        "stores.csv", "goods receipt GRN-121", "orders.csv", None]


def test_correcting_the_quantity_clears_it(reviewer):
    send_list(reviewer, ORDERS)
    send_list(reviewer, RECEIPTS)
    ready(reviewer, "11-goods-receipt.pdf")
    ready(reviewer, "10-purchase-order.pdf")
    invoice = ready(reviewer, "01-correct-total.pdf")
    assert invoice["state"] == "ready_for_review" and invoice["issues"] == []
    cell = invoice["lines"][0]["cells"]["quantity"]
    body = {"value": "41", "reason": "Testing the limit", "expected_version": invoice["version"]}
    after = reviewer.patch(f"/api/v1/documents/{invoice['id']}/fields/{cell['id']}", json=body).json()
    assert "MORE_THAN_RECEIVED" in codes(after) and "LINE_TOTAL_MISMATCH" in codes(after)


@pytest.mark.ocr
def test_a_scanned_receipt_counts(reviewer):
    send_list(reviewer, ORDERS)
    receipt = ready(reviewer, "12-goods-receipt-scanned.pdf")
    assert receipt["state"] == "ready_for_review" and receipt["document_type"] == "goods_receipt"
    assert receipt["order"]["reference"] == "PO-040"
    [line] = order(reviewer, "PO-040")["lines"]
    assert (line["accepted"], line["rejected"], line["left"]) == ("50", "2", "20")


# --- price, unknown items and a person's choice ------------------------------------------------

def test_price_and_unknown_item(reviewer):
    send_list(reviewer, ORDERS)
    send_list(reviewer, RECEIPTS)
    invoice = ready(reviewer, "15-price-increase.pdf")
    assert codes(invoice) == ["PRICE_HIGHER", "NOT_ON_ORDER"]

    url = f"/api/v1/documents/{invoice['id']}/lines/2/order-line"
    body = {"order_line": 2, "reason": "Same flux in a new bag size", "expected_version": invoice["version"]}
    assert reviewer.post(url, json={**body, "order_line": 9}).status_code == 404
    assert reviewer.post(url, json={**body, "reason": " "}).status_code == 422
    after = reviewer.post(url, json=body).json()
    assert codes(after) == ["PRICE_HIGHER"] and after["match"]["lines"][2]["how"] == "chosen by a person"
    assert reviewer.post(url, json=body).status_code == 409  # the page it was made on is out of date
    events = reviewer.get(f"/api/v1/documents/{invoice['id']}/history").json()["events"]
    assert events[1]["action"] == "line.chosen" and events[1]["details"]["item"] == "Foundry flux"


@pytest.mark.parametrize("role", ["uploader", "approver", "auditor"])
def test_only_reviewers_choose_lines_and_import(sign_in, reviewer, role):
    send_list(reviewer, ORDERS)
    invoice = ready(reviewer, "15-price-increase.pdf")
    other = sign_in(role, "gamma")
    body = {"order_line": 2, "reason": "Not allowed to", "expected_version": invoice["version"]}
    assert other.post(f"/api/v1/documents/{invoice['id']}/lines/2/order-line", json=body).status_code == 403
    assert send_list(other, ORDERS).status_code == 403


# --- separation, switches and simultaneous work ------------------------------------------------

def test_orders_stay_in_their_workspace(sign_in, reviewer):
    send_list(reviewer, ORDERS)
    outsider = sign_in("reviewer", "alpha")
    assert outsider.get("/api/v1/orders").json()["orders"] == []
    assert outsider.get(f"/api/v1/orders/{order(reviewer, 'PO-040')['id']}").status_code == 404
    invoice = ready(outsider, "14-too-many-billed.pdf")
    assert invoice["state"] == "ready_for_review" and invoice["matching"] is False  # alpha does not use matching


def test_the_database_refuses_an_order_line_in_another_workspace(reviewer, owner_engine):
    send_list(reviewer, ORDERS)
    with owner_engine.connect() as db, pytest.raises(Exception, match="violates foreign key"):
        db.execute(text("INSERT INTO purchase_order_line (order_id, line_no, tenant_id, description, quantity, unit_price, billed_before) "
                        "SELECT o.id, 99, t.id, 'x', 1, 1, 0 FROM purchase_order o, tenant t WHERE t.slug = 'beta' LIMIT 1"))


def test_the_application_cannot_rewrite_comparisons(reviewer):
    from app.db import sessions

    for statement in ("UPDATE match_run SET snapshot = '{}'", "DELETE FROM line_choice", "DELETE FROM purchase_order"):
        with sessions()() as db, pytest.raises(Exception, match="permission denied"):
            db.execute(text(statement))


def test_an_order_and_its_invoices_changed_at_the_same_moment(reviewer):
    """These touch each other's rows in opposite order, which must neither lock up nor leave an old answer."""
    paper = ready(reviewer, "10-purchase-order.pdf")
    ready(reviewer, "11-goods-receipt.pdf")
    invoices = [ready(reviewer, n) for n in ("01-correct-total.pdf", "02-wrong-total.pdf", "07-missing-date.pdf")]

    def change(job):
        document, key, value = job
        return correct(reviewer, document, key, value).status_code

    jobs = [(paper, "po_number", "PO-009"), *((i, "invoice_date", "13/12/2026") for i in invoices)]
    with ThreadPoolExecutor(4) as pool:
        replies = list(pool.map(change, jobs))
    assert replies[0] == 200 and set(replies) <= {200, 409}
    for invoice in invoices:
        assert "ORDER_NOT_FOUND" in codes(detail(reviewer, invoice["id"]))
    assert field(detail(reviewer, paper["id"]), "po_number")["value"] == "PO-009"


def test_the_queue_shows_the_number_of_every_kind_of_document(reviewer):
    ready(reviewer, "10-purchase-order.pdf")
    ready(reviewer, "11-goods-receipt.pdf")
    ready(reviewer, "01-correct-total.pdf")
    rows = reviewer.get("/api/v1/documents").json()["documents"]
    assert [(r["number"], r["total"]) for r in rows] == [("KF-1001", "1180.00"), ("GRN-101", None), ("PO-001", "4000.00")]
