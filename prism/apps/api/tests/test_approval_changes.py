"""What happens after a decision: changes, accepted differences and export."""

import csv
import io
import json
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import text

from app.services.exports import safe, to_csv
from tests.conftest import correct, detail, ready
from tests.deciding import SMALL, act, approved, approver, export, good, order_and_goods, second_invoice  # noqa: F401
from tests.orders import HEAD, ORDERS, RECEIPTS, codes, order, reviewer, send_list  # noqa: F401

pytestmark = pytest.mark.usefixtures("clean")


# --- changes after the decision ---------------------------------------------------------------------

def test_correcting_an_approved_invoice_cancels_it(reviewer, approver):
    order_and_goods(reviewer)
    invoice = approved(reviewer, approver)
    after = correct(reviewer, detail(reviewer, invoice["id"]), "invoice_date", "13/12/2026").json()
    assert after["state"] == "ready_for_review" and after["decision"]["status"] == "cancelled"
    assert order(reviewer, "PO-001")["lines"][0]["billed_before"] == "0"
    assert export(approver, after).status_code == 409


def test_a_changed_order_or_delivery_cancels_it(reviewer, approver):
    receipt = order_and_goods(reviewer)
    invoice = approved(reviewer, approver)
    send_list(reviewer, SMALL.format(50))  # still enough, but not what was approved
    after = detail(reviewer, invoice["id"])
    assert after["state"] == "ready_for_review" and after["decision"]["cancelled_because"] == "orders.csv"
    invoice = good(approver, good(reviewer, after, "submit"), "approve")
    cell = receipt["lines"][0]["cells"]["rejected"]
    body = {"value": "4", "reason": "Testing", "expected_version": receipt["version"]}
    reviewer.patch(f"/api/v1/documents/{receipt['id']}/fields/{cell['id']}", json=body)  # the receipt has a problem now
    after = detail(reviewer, invoice["id"])
    assert after["state"] == "needs_review" and "GRN-101" in after["decision"]["cancelled_because"]


def test_more_goods_or_other_invoices_do_not_cancel_it(reviewer, approver):
    order_and_goods(reviewer)
    invoice = approved(reviewer, approver)
    send_list(reviewer, b"supplier,order_number,receipt_number,received_date,item_code,description,accepted,rejected,unit\n"
                        b"Kestrel Fasteners,PO-001,GRN-500,2026-12-20,KF-M8,M8 hex bolt box,5,0,BOX\n", "stores.csv")
    good(approver, good(reviewer, second_invoice(reviewer), "submit"), "approve")
    after = detail(reviewer, invoice["id"])
    assert after["state"] == "approved" and after["version"] == invoice["version"]
    assert order(reviewer, "PO-001")["lines"][0]["billed_before"] == "20"


def test_moving_lines_on_an_order_keeps_what_was_billed(reviewer, approver):
    order_and_goods(reviewer)
    done = approved(reviewer, approver)
    assert export(approver, done).status_code == 201
    send_list(reviewer, HEAD + "Kestrel Fasteners,PO-001,INR,KF-NEW,New item,5,BOX,1.00,0\nKestrel Fasteners,PO-001,INR,KF-M8,M8 hex bolt box,40,BOX,100.00,0\n")
    lines = {x["sku"]: x["billed_before"] for x in order(reviewer, "PO-001")["lines"]}
    assert lines == {"KF-NEW": "0", "KF-M8": "10"}
    assert detail(reviewer, done["id"])["decision"]["outdated_because"] is None
    send_list(reviewer, HEAD + "Kestrel Fasteners,PO-001,INR,KF-NEW,New item,5,BOX,1.00,0\n")
    assert order(reviewer, "PO-001")["problems"]  # the item is gone, and PRISM says so
    after = detail(reviewer, done["id"])
    assert after["state"] == "exported" and after["decision"]["outdated_because"] == "orders.csv"


# --- accepting a known difference ---------------------------------------------------------------------

def test_an_agreed_price_rise(reviewer, approver):
    send_list(reviewer, ORDERS)
    send_list(reviewer, RECEIPTS)
    invoice = ready(reviewer, "15-price-increase.pdf")
    seen = detail(approver, invoice["id"])
    assert [i["acceptable"] for i in seen["issues"]] == [True, True] and seen["actions"] == ["accept", "reject"]
    assert act(reviewer, invoice, "accept", code="PRICE_HIGHER", row=0, reason="Agreed").status_code == 403
    one = good(approver, seen, "accept", code="PRICE_HIGHER", row=0, reason="Agreed on the phone")
    assert one["state"] == "needs_review"
    both = good(approver, one, "accept", code="NOT_ON_ORDER", row=2, reason="Urgent extra order")
    assert both["state"] == "ready_for_review"
    assert {i["details"]["accepted_by"] for i in both["issues"]} == {"gamma approver"}

    # It covers this price only.
    cell = both["lines"][0]["cells"]["unit_price"]
    body = {"value": "260", "reason": "Testing", "expected_version": both["version"]}
    after = reviewer.patch(f"/api/v1/documents/{invoice['id']}/fields/{cell['id']}", json=body).json()
    assert any(i["code"] == "PRICE_HIGHER" and i["severity"] == "blocking" for i in after["issues"])
    cell = after["lines"][0]["cells"]["unit_price"]
    body = {"value": "259", "reason": "Testing", "expected_version": after["version"]}
    after = reviewer.patch(f"/api/v1/documents/{invoice['id']}/fields/{cell['id']}", json=body).json()
    assert after["state"] == "ready_for_review"  # back to the accepted price, written as 259 instead of 259.00


def test_missing_goods_cannot_be_accepted(reviewer, approver):
    send_list(reviewer, ORDERS)
    invoice = ready(reviewer, "14-too-many-billed.pdf")
    assert codes(invoice) == ["NOT_RECEIVED"]
    reply = act(approver, invoice, "accept", code="NOT_RECEIVED", row=None, reason="Trust me")
    assert reply.status_code == 422 and reply.json()["error"]["code"] == "CANNOT_BE_ACCEPTED"


def test_a_corrected_invoice_may_replace_a_rejected_one(reviewer, approver):
    order_and_goods(reviewer)
    first = good(approver, ready(reviewer, "01-correct-total.pdf"), "reject", reason="Wrong address")
    second = correct(reviewer, second_invoice(reviewer), "invoice_number", "KF-1001").json()
    assert second["state"] == "ready_for_review"
    good(approver, good(reviewer, second, "submit"), "approve")
    assert codes(good(reviewer, first, "reopen", reason="Testing")) == ["DUPLICATE_INVOICE"]


# --- export -------------------------------------------------------------------------------------------

def test_export_once_in_two_formats(sign_in, reviewer, approver):
    order_and_goods(reviewer)
    done = approved(reviewer, approver)
    [waiting] = approver.get("/api/v1/exports").json()["ready"]
    assert (waiting["number"], waiting["total"], waiting["version"]) == ("KF-1001", "1180.00", done["version"])
    assert export(reviewer, done).status_code == 403
    key = str(uuid.uuid4())
    first = export(approver, done, key=key)
    assert first.status_code == 201 and export(approver, done, key=key).json() == first.json()  # a repeated click
    assert export(approver, done).status_code == 409
    [batch] = approver.get("/api/v1/exports").json()["exports"]
    assert (batch["number"], batch["invoices"], batch["created_by"]) == (1, 1, "gamma approver")

    url = f"/api/v1/exports/{batch['id']}/download"
    [row] = csv.DictReader(io.StringIO(approver.get(url).content.decode("utf-8-sig")))
    assert (row["invoice_number"], row["grand_total"], row["line_quantity"], row["line_total"]) == ("KF-1001", "1180.00", "10", "1000.00")
    [record] = json.loads(approver.get(url, params={"format": "json"}).content)["invoices"]
    assert record["approval"]["submitted_by"] == "gamma reviewer" and record["source_sha256"] == done["sha256"]
    assert record["approval"]["document_version"] == done["version"] - 1
    assert sign_in("auditor", "gamma").get(url).status_code == 200 and reviewer.get(url).status_code == 403

    final = detail(reviewer, done["id"])
    assert final["state"] == "exported" and not final["can_correct"] and final["actions"] == []
    assert correct(reviewer, final, "invoice_date", "13/12/2026").status_code == 409


def test_two_exports_at_the_same_moment(sign_in, reviewer, approver):
    order_and_goods(reviewer)
    done = approved(reviewer, approver)
    people = [sign_in("approver", "gamma") for _ in range(2)]
    with ThreadPoolExecutor(2) as pool:
        assert sorted(r.status_code for r in pool.map(lambda c: export(c, done), people)) == [201, 409]


@pytest.mark.parametrize("text_in, out", [("=1+1", "'=1+1"), (" @SUM(A1)", "' @SUM(A1)"), ("+91 20", "'+91 20"), ("-5.00", "-5.00"),
                                          ("-2+3", "'-2+3"), ("\t=1", "'\t=1"), ("Kestrel", "Kestrel"), (None, "")])
def test_spreadsheet_formulas_are_made_harmless(text_in, out):
    assert safe(text_in) == out


def test_csv_with_nothing_in_it_still_has_headings():
    assert to_csv(1, []).decode("utf-8-sig").startswith("export_number,document_id")


@pytest.mark.parametrize("statement", ["UPDATE export_line SET record = '{}'", "DELETE FROM approval", "UPDATE approval_line SET quantity = 0",
                                       "UPDATE approval SET submitted_by = NULL", "DELETE FROM accepted_difference"])
def test_the_application_cannot_rewrite_decisions(statement):
    from app.db import sessions

    with sessions()() as db, pytest.raises(Exception, match="permission denied"):
        db.execute(text(statement))
