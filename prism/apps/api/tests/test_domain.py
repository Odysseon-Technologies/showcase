from datetime import date
from decimal import Decimal

import pytest

from app.domain.normalize import normalize, parse_date, parse_money, parse_quantity
from app.domain.schemas import all_schemas
from app.domain.states import InvalidTransition, ensure_transition
from app.domain.validation import Value, check


@pytest.mark.parametrize("text, expected", [
    ("1,180.00", "1180.00"), ("1,63,063.40", "163063.40"), ("INR 1,180.00", "1180.00"), ("Rs. 465.75", "465.75"),
    ("₹12", "12"), ("(250.00)", "-250.00"), ("0.00", "0.00"), ("500/-", "500"),
])
def test_money(text, expected):
    assert parse_money(text) == Decimal(expected)


@pytest.mark.parametrize("text", ["", "abc", "1.234,56", "12,34", "1 2 3", "XYZ 100", "KF-1001", "1,18O.00"])
def test_unclear_money_is_not_guessed(text):
    assert parse_money(text) is None


def test_dates_follow_the_workspace_setting():
    assert parse_date("05-12-2026", "DMY") == date(2026, 12, 5)
    assert parse_date("05-12-2026", "MDY") == date(2026, 5, 12)
    assert parse_date("12 Dec 2026") == date(2026, 12, 12)
    assert parse_date("31/02/2026") is None


def test_dollar_sign_alone_is_ambiguous():
    assert normalize("currency", "$") is None
    assert normalize("currency", "USD") == "USD"


def test_quantity_with_unit():
    assert parse_quantity("40 NOS") == (Decimal("40"), "NOS")


def invoice(total="1180.00", *, quantity="10", tax="180.00", line_total="1000.00", subtotal="1000.00", **extra):
    header = {"vendor_name": "Kestrel", "invoice_number": "KF-1", "invoice_date": "2026-12-12", "currency": "INR",
              "subtotal": subtotal, "tax_total": tax, "grand_total": total, **extra}
    line = {"description": "Bolts", "quantity": quantity, "unit_price": "100.00", "line_total": line_total}
    return [Value(k, v) for k, v in header.items()] + [Value(k, v, 0) for k, v in line.items()]


def problems(values):
    return check(all_schemas()["invoice"], values, tolerance=Decimal("1.00"), line_tolerance=Decimal("0.05"))


def codes(values):
    return [i.code for i in problems(values)]


def test_golden_invoice_adds_up():
    """10 units at INR 100 is 1,000; tax 180; total 1,180."""
    assert codes(invoice()) == []


def test_golden_mismatch_of_eight_rupees():
    [issue] = problems(invoice("1188.00"))
    assert (issue.code, issue.severity) == ("TOTAL_MISMATCH", "blocking")
    assert issue.details == {"expected": "1180.00", "stated": "1188.00", "difference": "8.00", "tolerance": "1.00"}


def test_tolerance_edge():
    assert codes(invoice("1181.00")) == []
    assert codes(invoice("1181.01")) == ["TOTAL_MISMATCH"]


def test_wrong_quantity_is_caught_on_the_line():
    assert codes(invoice(quantity="16")) == ["LINE_TOTAL_MISMATCH"]


def test_missing_values_block():
    assert codes(invoice(invoice_date=None)) == ["REQUIRED_FIELD_MISSING"]
    assert "LINE_INCOMPLETE" in codes(invoice(quantity=None))


def test_missing_tax_warns_and_is_counted_as_zero():
    issues = problems(invoice("1000.00", tax=None))
    assert [(i.code, i.severity) for i in issues] == [("TAX_NOT_STATED", "warning")]


def test_split_taxes_shipping_and_discount():
    values = invoice("1230.00", tax=None, tax_cgst="90.00", tax_sgst="90.00", shipping_total="100.00", discount_total="50.00")
    assert codes(values) == []


def test_zero_value_invoice():
    assert codes([*(v for v in invoice("0.00", tax="0.00", subtotal="0.00") if v.row is None),
                  Value("description", "Sample", 0), Value("quantity", "1", 0), Value("unit_price", "0.00", 0),
                  Value("line_total", "0.00", 0)]) == []


def test_hard_to_read_value_needs_a_person():
    values = invoice()
    values[1].engine_score = 0.55
    assert codes(values) == ["LOW_OCR_SCORE"]
    values[1].human_checked = True
    assert codes(values) == []


def test_state_machine_refuses_shortcuts():
    ensure_transition("processing", "needs_review")
    with pytest.raises(InvalidTransition):
        ensure_transition("queued", "ready_for_review")
