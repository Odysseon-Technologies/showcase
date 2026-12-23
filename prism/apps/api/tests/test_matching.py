"""The matching rules on their own. The first test is the example from the brief."""

from dataclasses import replace
from decimal import Decimal as D

import pytest

from app.domain.imports import BadFile, read_csv
from app.domain.matching import Invoice, Item, Order, Receipt, Rules, balances, match, same_party
from tests.conftest import DOCS

RULES = Rules(D("1.00"), D("1"), {"pcs": ("pcs", D(1)), "nos": ("pcs", D(1)), "dozen": ("pcs", D(12))})
WASHER = Item(0, "KF-W12", "M12 spring washer box", D(100), "BOX", D(50))
ORDER = Order("Kestrel Fasteners", "PO-001", "INR", (replace(WASHER, billed_before=D(30)),))


def receipt(accepted, reference="GRN-001", vendor="Kestrel Fasteners", **changes):
    return Receipt(vendor, reference, "PO-001", "2026-12-10", (replace(WASHER, quantity=D(accepted), price=None, **changes),))


def bill(quantity, price=50, **changes):
    head = {k: changes.pop(k) for k in ("vendor", "order_reference", "currency") if k in changes}
    return Invoice(**{"vendor": "Kestrel Fasteners", "order_reference": "PO-001", "currency": "INR"} | head,
                   lines=(replace(WASHER, quantity=D(quantity), price=D(str(price)), **changes),))


def run(invoice, orders=(ORDER,), receipts=(receipt(80),), rules=RULES, **more):
    return match(invoice, list(orders), list(receipts), rules, **more)


def codes(*args, **more):
    return [(i.code, i.severity) for i in run(*args, **more).issues]


def test_the_example_from_the_brief():
    """100 ordered, 80 accepted, 30 billed before. 60 is 10 too many, 50 is fine."""
    [issue] = run(bill(60)).issues
    assert (issue.code, issue.severity, issue.row, issue.field_keys) == ("MORE_THAN_RECEIVED", "blocking", 0, ["quantity"])
    assert issue.details["left"] == "50" and issue.details["too_many"] == "10"
    assert issue.message == "Line 1 bills 60 BOX, but only 50 can be billed. 80 were accepted and 30 are already billed."
    assert codes(bill(50)) == []


def test_several_deliveries_add_up_and_rejected_goods_do_not_count():
    parts = [receipt(50, rejected=D(20)), receipt(30, "GRN-002")]
    [balance], uncounted = balances(ORDER, parts, RULES)
    assert (balance.accepted, balance.rejected, balance.left, uncounted) == (80, 20, 50, [])
    assert codes(bill(50), receipts=parts) == [] and codes(bill(51), receipts=parts) == [("MORE_THAN_RECEIVED", "blocking")]


def test_a_generous_delivery_does_not_raise_the_limit_above_the_order():
    assert codes(bill(70), receipts=[receipt(120)]) == []
    assert codes(bill(71), receipts=[receipt(120)]) == [("MORE_THAN_ORDERED", "blocking")]


def test_nothing_received():
    assert codes(bill(10), receipts=[]) == [("NOT_RECEIVED", "blocking")]
    assert codes(bill(10), receipts=[receipt(0, rejected=D(80))]) == [("NOT_RECEIVED", "blocking")]


def test_two_invoice_lines_for_one_item_are_added_together():
    one = bill(30).lines[0]
    double = replace(bill(30), lines=(one, replace(one, line=1)))
    [issue] = run(double).issues
    assert issue.code == "MORE_THAN_RECEIVED" and issue.message.startswith("Lines 1 and 2 bill")


@pytest.mark.parametrize("price, expected", [
    ("50.50", []), ("50.51", [("PRICE_HIGHER", "blocking")]), ("49.50", []), ("49.49", [("PRICE_LOWER", "warning")])])
def test_the_stricter_price_limit_decides(price, expected):
    assert codes(bill(10, price)) == expected  # 1% of 50 is 0.50, which is stricter than 1.00


def test_the_wrong_order_supplier_or_currency_stops_the_comparison():
    assert codes(bill(10, order_reference=None)) == [("ORDER_NUMBER_MISSING", "blocking")]
    assert codes(bill(10), orders=[]) == [("ORDER_NOT_FOUND", "blocking")]
    assert codes(bill(10, vendor="Northgate Alloys")) == [("WRONG_SUPPLIER", "blocking")]
    assert codes(bill(10, currency="USD")) == [("CURRENCY_DIFFERS", "blocking")]
    assert run(bill(10, currency="USD")).lines == []


def test_two_suppliers_may_use_the_same_order_number():
    other = replace(ORDER, vendor="Northgate Alloys")
    assert run(bill(10), orders=[other, ORDER]).order == 1


def test_names_in_other_scripts_are_not_all_the_same():
    assert not same_party("देव फास्टनर्स", "कमल फास्टनर्स") and same_party("देव फास्टनर्स", "देव  फास्टनर्स.") and not same_party("-", ".")


def test_receipts_from_another_supplier_do_not_count():
    assert codes(bill(10), receipts=[receipt(80, vendor="Northgate Alloys")]) == [("NOT_RECEIVED", "blocking")]


def test_similar_is_not_enough_but_a_person_may_choose():
    near = bill(10, sku=None, description="M12 spring washers box")
    assert codes(near) == [("NOT_ON_ORDER", "blocking")]
    assert codes(bill(10, sku="KF-W14")) == [("NOT_ON_ORDER", "blocking")]  # same words, different code
    result = run(near, chosen={0: 0})
    assert result.issues == [] and result.lines[0].how == "chosen by a person"
    assert codes(near, chosen={0: 7}) == [("NOT_ON_ORDER", "blocking")]  # a line the order does not have
    assert run(bill(10, sku=None)).lines[0].how == "same description"


def test_a_code_that_appears_twice_on_the_order_needs_a_person():
    twice = replace(ORDER, lines=(WASHER, replace(WASHER, line=1, price=D(55))))
    assert codes(bill(10), orders=[twice])[0] == ("SEVERAL_ORDER_LINES", "blocking")


def test_units():
    assert codes(bill(10, unit="PCS")) == [("UNIT_DIFFERS", "blocking")]
    assert codes(bill(10, unit=None)) == [("UNIT_NOT_STATED", "warning")]
    pieces = replace(ORDER, lines=(replace(WASHER, unit="NOS", price=D(5)),))
    arrived = [receipt(100, unit="PCS")]
    result = run(bill(5, 60, unit="Dozen"), orders=[pieces], receipts=arrived)
    assert result.issues == [] and (result.lines[0].quantity, result.lines[0].price) == (60, 5)
    assert codes(bill(9, 60, unit="Dozen"), orders=[pieces], receipts=arrived) == [("MORE_THAN_RECEIVED", "blocking")]


def test_other_waiting_invoices_give_a_warning():
    assert codes(bill(30), waiting={0: D(20)}) == []
    assert codes(bill(30), waiting={0: D(21)}) == [("OTHER_INVOICES_WAITING", "warning")]


def test_a_receipt_line_that_cannot_be_tied_to_the_order_is_mentioned():
    assert ("RECEIPT_LINE_NOT_COUNTED", "warning") in codes(bill(10), receipts=[receipt(80), receipt(5, "GRN-9", unit="PCS")])


# --- CSV files --------------------------------------------------------------------------------

HEAD = b"supplier,order_number,currency,item_code,description,quantity,unit,unit_price,already_billed\n"


def test_the_sample_lists():
    folder = DOCS.parent / "procurement"
    orders = read_csv((folder / "orders.csv").read_bytes(), "DMY")
    receipts = read_csv((folder / "receipts.csv").read_bytes(), "DMY")
    assert (orders.kind, len(orders.records), orders.refused) == ("orders", 4, [])
    assert (receipts.kind, len(receipts.records), receipts.refused) == ("receipts", 3, [])
    [washers] = [o for o in orders.records if o.reference == "PO-040"]
    assert (washers.lines[0].quantity, washers.lines[0].billed_before, washers.lines[0].price) == (100, 30, 50)


def test_an_order_with_one_bad_row_is_refused_whole():
    result = read_csv(HEAD + b"A,PO-1,INR,X,Bolt,10,BOX,5,\nA,PO-1,INR,Y,Nut,ten,BOX,5,\nB,PO-2,INR,X,Bolt,10,BOX,5,0\n", "DMY")
    assert [o.reference for o in result.records] == ["PO-2"]
    assert result.refused == [{"row": 3, "reference": "PO-1", "reason": "Row 3 has a quantity that is not valid."}]


@pytest.mark.parametrize("row, reason", [
    (b"A,,INR,X,Bolt,10,BOX,5,", "has no order number"), (b"A,PO-1,INR,X,Bolt,-5,BOX,5,", "has a quantity that is not valid"),
    (b"A,PO-1,ZZZ,X,Bolt,5,BOX,5,", "has a currency that is not valid"), (b"A,PO-1,INR", "has the wrong number of columns")])
def test_bad_rows_say_why(row, reason):
    [refused] = read_csv(HEAD + row, "DMY").refused
    assert reason in refused["reason"]


def test_rows_of_one_order_must_agree():
    [refused] = read_csv(HEAD + b"A,PO-1,INR,X,Bolt,1,BOX,5,\nA,PO-1,USD,Y,Nut,1,BOX,5,\n", "DMY").refused
    assert "disagree about the currency" in refused["reason"]


@pytest.mark.parametrize("data", [b"", b"a,b\n1,2\n", b"\xff\xfe\x00", HEAD + b'"A,PO-1', b"%PDF-1.7"])
def test_other_files_are_refused(data):
    with pytest.raises(BadFile):
        read_csv(data, "DMY")


def test_a_very_long_list_and_a_formula_are_refused():
    with pytest.raises(BadFile, match="more than 5000 rows"):
        read_csv(HEAD + b"A,PO-1,INR,X,Bolt,1,BOX,5,\n" * 5001, "DMY")
    [refused] = read_csv(HEAD + b"A,PO-1,INR,X,Bolt,=1+1,BOX,5,\n", "DMY").refused
    assert "quantity that is not valid" in refused["reason"]


def test_repeated_messages_are_said_once():
    lines = tuple(Item(i, f"A-{i}", f"Part {i}", D("5"), "PCS", D("10")) for i in range(3))
    order = Order("Kestrel Fasteners", "PO-9", "INR", lines)
    invoice = Invoice("Kestrel Fasteners", "PO-9", "INR", lines)
    [issue] = match(invoice, [order], [], RULES).issues
    assert issue.code == "NOT_RECEIVED" and issue.message == "No delivery has been recorded for order PO-9 yet."
    receipt = Receipt("Kestrel Fasteners", "GRN-9", "PO-9", "2026-12-10", lines)
    [issue] = match(invoice, [order], [receipt], RULES, waiting={0: D("5"), 1: D("5")}).issues
    assert issue.code == "OTHER_INVOICES_WAITING" and "on 2 lines" in issue.message
