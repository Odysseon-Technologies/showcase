"""Shared by the two groups of tests about approval and export."""

import uuid

import pytest

from tests.conftest import correct, ready
from tests.orders import HEAD, send_list

SMALL = HEAD + "Kestrel Fasteners,PO-001,INR,KF-M8,M8 hex bolt box,{},BOX,100.00,0\n"  # 40 arrive, each invoice bills 10


@pytest.fixture
def approver(sign_in):
    return sign_in("approver", "gamma")


def act(client, document, action, **body):
    return client.post(f"/api/v1/documents/{document['id']}/{action}", json={"expected_version": document["version"], **body})


def good(client, document, action, **body):
    reply = act(client, document, action, **body)
    assert reply.status_code == 200, reply.text
    return reply.json()


def order_and_goods(reviewer, ordered=40):
    send_list(reviewer, SMALL.format(ordered))
    return ready(reviewer, "11-goods-receipt.pdf")


def approved(reviewer, approver, name="01-correct-total.pdf"):
    return good(approver, good(reviewer, ready(reviewer, name), "submit"), "approve")


def second_invoice(reviewer):
    return correct(reviewer, ready(reviewer, "02-wrong-total.pdf"), "grand_total", "1180").json()


def export(client, *documents, key=None):
    body = {"request_key": key or str(uuid.uuid4()), "invoices": [{"id": d["id"], "version": d["version"]} for d in documents]}
    return client.post("/api/v1/exports", json=body)


def history(client, document):
    return [e["action"] for e in client.get(f"/api/v1/documents/{document['id']}/history").json()["events"]]
