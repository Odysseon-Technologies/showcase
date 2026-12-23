"""Who may decide on an invoice, and that the same goods are never used twice."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import text

from tests.conftest import detail, ready
from tests.deciding import act, approved, approver, export, good, history, order_and_goods, second_invoice  # noqa: F401
from tests.orders import codes, order, reviewer  # noqa: F401

pytestmark = pytest.mark.usefixtures("clean")


# --- who may do what ----------------------------------------------------------------------------

def test_submit_approve_and_history(reviewer, approver):
    order_and_goods(reviewer)
    invoice = ready(reviewer, "01-correct-total.pdf")
    assert invoice["actions"] == ["submit"] and detail(approver, invoice["id"])["actions"] == ["reject"]
    assert act(approver, invoice, "approve").status_code == 409  # nobody submitted it
    waiting = good(reviewer, invoice, "submit")
    assert waiting["state"] == "awaiting_approval" and waiting["actions"] == []
    done = good(approver, waiting, "approve")
    assert done["state"] == "approved"
    assert (done["decision"]["submitted_by"], done["decision"]["decided_by"]) == ("gamma reviewer", "gamma approver")
    assert history(reviewer, invoice)[:2] == ["document.approved", "document.submitted"]
    [line] = order(reviewer, "PO-001")["lines"]
    assert (line["billed_before"], line["waiting"], line["left"]) == ("10", "0", "30")


@pytest.mark.parametrize("role", ["uploader", "reviewer", "auditor"])
def test_only_approvers_decide(sign_in, reviewer, role):
    order_and_goods(reviewer)
    waiting = good(reviewer, ready(reviewer, "01-correct-total.pdf"), "submit")
    other = sign_in(role, "gamma")
    assert act(other, waiting, "approve").status_code == 403
    assert act(other, waiting, "reject", reason="Not allowed to").status_code == 403
    assert act(other, waiting, "accept", code="PRICE_HIGHER", row=0, reason="Not allowed to").status_code == 403
    assert detail(reviewer, waiting["id"])["state"] == "awaiting_approval"


def test_nobody_approves_their_own_work(reviewer, approver, owner_engine):
    """An administrator may review and may approve, but never both on one invoice."""
    order_and_goods(reviewer)
    fixed = second_invoice(reviewer)
    with owner_engine.begin() as db:
        db.execute(text("UPDATE membership SET role = 'tenant_admin' FROM app_user u WHERE u.id = user_id AND u.email = 'reviewer@gamma.example.test'"))
    try:
        waiting = good(reviewer, fixed, "submit")
        assert waiting["actions"] == [] and waiting["not_yours"]
        reply = act(reviewer, waiting, "approve")
        assert reply.status_code == 403 and reply.json()["error"]["code"] == "OWN_WORK"
        assert act(reviewer, waiting, "reject", reason="Changed my mind").json()["error"]["code"] == "OWN_WORK"
    finally:
        with owner_engine.begin() as db:
            db.execute(text("UPDATE membership SET role = 'reviewer' FROM app_user u WHERE u.id = user_id AND u.email = 'reviewer@gamma.example.test'"))
    assert good(approver, waiting, "approve")["state"] == "approved"


def test_open_problems_orders_and_receipts_cannot_be_submitted(reviewer):
    receipt = order_and_goods(reviewer)
    assert receipt["actions"] == [] and act(reviewer, receipt, "submit").status_code == 409
    wrong = ready(reviewer, "02-wrong-total.pdf")
    assert wrong["actions"] == [] and act(reviewer, wrong, "submit").status_code == 409


def test_another_workspace_cannot_touch_it(sign_in, reviewer, approver):
    order_and_goods(reviewer)
    waiting = good(reviewer, ready(reviewer, "01-correct-total.pdf"), "submit")
    outsider = sign_in("approver", "alpha")
    assert act(outsider, waiting, "approve").status_code == 404
    done = good(approver, waiting, "approve")
    assert export(outsider, done).status_code == 404
    batch = export(approver, done).json()
    assert outsider.get(f"/api/v1/exports/{batch['id']}/download").status_code == 404
    assert outsider.get("/api/v1/exports").json() == {"ready": [], "exports": []}


# --- the same goods are never used twice ----------------------------------------------------------

def test_an_approval_uses_up_the_goods(reviewer, approver):
    order_and_goods(reviewer, ordered=15)
    first, second = ready(reviewer, "01-correct-total.pdf"), second_invoice(reviewer)
    second = good(reviewer, second, "submit")  # both fit on their own, so this is only a warning
    good(approver, good(reviewer, detail(reviewer, first["id"]), "submit"), "approve")
    after = detail(reviewer, second["id"])
    assert after["state"] == "needs_review" and codes(after) == ["MORE_THAN_ORDERED"]
    assert after["decision"]["status"] == "cancelled" and "KF-1001" in after["decision"]["cancelled_because"]
    assert act(approver, second, "approve").status_code == 409


@pytest.mark.parametrize("attempt", range(3))
def test_two_approvals_at_the_same_moment(sign_in, reviewer, attempt):
    order_and_goods(reviewer, ordered=15)
    invoices = [ready(reviewer, "01-correct-total.pdf"), second_invoice(reviewer)]
    for invoice in invoices:
        good(reviewer, detail(reviewer, invoice["id"]), "submit")
    waiting = [detail(reviewer, i["id"]) for i in invoices]
    people = [sign_in("approver", "gamma") for _ in waiting]
    with ThreadPoolExecutor(2) as pool:
        replies = list(pool.map(lambda job: act(job[0], job[1], "approve").status_code, zip(people, waiting, strict=True)))
    assert sorted(replies) == [200, 409]
    assert sorted(detail(reviewer, i["id"])["state"] for i in waiting) == ["approved", "needs_review"]
    [line] = order(reviewer, "PO-001")["lines"]
    assert (line["billed_before"], line["left"]) == ("10", "5")


def test_rejecting_frees_the_goods(reviewer, approver):
    order_and_goods(reviewer, ordered=15)
    first = approved(reviewer, approver)
    second = second_invoice(reviewer)
    assert codes(second) == ["MORE_THAN_ORDERED"]
    assert act(approver, first, "reject", reason=" ").status_code == 422
    rejected = good(approver, first, "reject", reason="Supplier withdrew it")
    assert rejected["state"] == "rejected" and rejected["decision"]["reason"] == "Supplier withdrew it"
    second = detail(reviewer, second["id"])
    assert second["state"] == "ready_for_review"
    good(approver, good(reviewer, second, "submit"), "approve")
    assert codes(good(reviewer, rejected, "reopen", reason="Supplier sent it again")) == ["MORE_THAN_ORDERED"]
