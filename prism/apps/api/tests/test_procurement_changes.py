"""What happens to invoices when orders, receipts or other invoices change."""

import pytest

from tests.conftest import correct, detail, ready
from tests.orders import HEAD, ORDERS, RECEIPTS, codes, order, reviewer, send_list  # noqa: F401

pytestmark = pytest.mark.usefixtures("clean")


def test_two_invoices_for_the_same_goods_warn_each_other(reviewer):
    send_list(reviewer, HEAD + "Kestrel Fasteners,PO-001,INR,KF-M8,M8 hex bolt box,15,BOX,100.00,0\n")
    ready(reviewer, "11-goods-receipt.pdf")
    first = ready(reviewer, "01-correct-total.pdf")
    assert first["issues"] == []
    second = ready(reviewer, "02-wrong-total.pdf")
    assert "OTHER_INVOICES_WAITING" in codes(second)
    first = detail(reviewer, first["id"])  # checked again because of the second one
    assert codes(first) == ["OTHER_INVOICES_WAITING"] and first["state"] == "ready_for_review"
    rows = {r["id"]: r for r in reviewer.get("/api/v1/documents").json()["documents"]}
    assert (rows[first["id"]]["blocking_issues"], rows[first["id"]]["warnings"]) == (0, 1)

    # Once the second one looks like a copy of the first, "duplicate" is the message that matters.
    copy = correct(reviewer, detail(reviewer, second["id"]), "invoice_number", "KF-1001").json()
    assert "DUPLICATE_INVOICE" in codes(copy) and "OTHER_INVOICES_WAITING" not in codes(copy)
    assert detail(reviewer, first["id"])["issues"] == []


def test_an_unchanged_answer_is_not_checked_again(reviewer):
    ready(reviewer, "10-purchase-order.pdf")
    ready(reviewer, "11-goods-receipt.pdf")
    invoice = ready(reviewer, "01-correct-total.pdf")
    receipt = send_list(reviewer, RECEIPTS)
    assert receipt.status_code == 201
    assert detail(reviewer, invoice["id"])["version"] == invoice["version"]


def test_correcting_an_order_changes_its_invoices(reviewer):
    paper = ready(reviewer, "10-purchase-order.pdf")
    ready(reviewer, "11-goods-receipt.pdf")
    invoice = ready(reviewer, "01-correct-total.pdf")
    assert invoice["state"] == "ready_for_review"
    moved = correct(reviewer, paper, "po_number", "PO-009").json()
    assert moved["state"] == "ready_for_review"
    assert codes(detail(reviewer, invoice["id"])) == ["ORDER_NOT_FOUND"]
    correct(reviewer, moved, "po_number", "PO-001")
    assert detail(reviewer, invoice["id"])["state"] == "ready_for_review"


def test_the_same_order_twice_is_refused(reviewer):
    send_list(reviewer, HEAD + "Kestrel Fasteners,PO-001,INR,KF-M8,M8 hex bolt box,10,BOX,100.00,0\n")
    paper = ready(reviewer, "10-purchase-order.pdf")
    assert codes(paper) == ["DUPLICATE_ORDER"]
    assert order(reviewer, "PO-001")["lines"][0]["ordered"] == "10"  # the first one still counts


def test_the_same_receipt_is_not_counted_twice(reviewer):
    ready(reviewer, "10-purchase-order.pdf")
    ready(reviewer, "11-goods-receipt.pdf")
    again = ready(reviewer, "11-goods-receipt.pdf")
    assert codes(again) == ["DUPLICATE_FILE"]
    assert order(reviewer, "PO-001")["lines"][0]["accepted"] == "40"


def test_a_receipt_with_an_open_problem_does_not_count(reviewer):
    ready(reviewer, "10-purchase-order.pdf")
    receipt = ready(reviewer, "11-goods-receipt.pdf")
    invoice = ready(reviewer, "01-correct-total.pdf")
    cell = receipt["lines"][0]["cells"]["rejected"]
    body = {"value": "4", "reason": "Testing", "expected_version": receipt["version"]}
    after = reviewer.patch(f"/api/v1/documents/{receipt['id']}/fields/{cell['id']}", json=body).json()
    assert codes(after) == ["RECEIPT_COUNT_MISMATCH"]
    invoice = detail(reviewer, invoice["id"])
    assert sorted(codes(invoice)) == ["NOT_RECEIVED", "RECEIPT_NOT_READY"] and invoice["state"] == "needs_review"


def test_sending_a_list_again(reviewer):
    send_list(reviewer, ORDERS)
    again = send_list(reviewer, ORDERS).json()
    assert (again["added"], again["updated"], again["unchanged"]) == ([], [], 4)
    changed = send_list(reviewer, ORDERS.replace(b"box,100,BOX,50.00,30", b"box,120,BOX,50.00,30")).json()
    assert changed["updated"] == ["PO-040"] and order(reviewer, "PO-040")["lines"][0]["ordered"] == "120"
    ready(reviewer, "10-purchase-order.pdf")
    [refused] = send_list(reviewer, HEAD + "Kestrel Fasteners,PO-001,INR,KF-M8,M8 hex bolt box,90,BOX,100.00,0\n").json()["refused"]
    assert "was already read from 10-purchase-order.pdf" in refused["reason"]


def test_bad_lists_are_refused(reviewer):
    assert send_list(reviewer, b"hello").json()["error"]["code"] == "BAD_LIST"
    assert send_list(reviewer, b"x" * (2 * 1024 * 1024 + 1)).json()["error"]["code"] == "FILE_TOO_LARGE"
    assert reviewer.get("/api/v1/orders").json() == {"total": 0, "orders": []}
