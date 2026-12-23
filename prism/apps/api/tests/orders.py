"""Shared by the two groups of tests about orders and deliveries."""

import pytest

from tests.conftest import DOCS

ORDERS, RECEIPTS = ((DOCS.parent / "procurement" / name).read_bytes() for name in ("orders.csv", "receipts.csv"))
HEAD = "supplier,order_number,currency,item_code,description,quantity,unit,unit_price,already_billed\n"


def send_list(client, data, name="orders.csv"):
    return client.post("/api/v1/procurement/imports", files={"file": (name, data)})


def codes(document):
    return [i["code"] for i in document["issues"]]


def order(client, reference):
    [found] = client.get("/api/v1/orders", params={"q": reference}).json()["orders"]
    return client.get(f"/api/v1/orders/{found['id']}").json()


@pytest.fixture
def reviewer(sign_in):
    return sign_in("reviewer", "gamma")
