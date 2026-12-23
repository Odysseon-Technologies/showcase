"""The real reader and rules on real files. Tests marked ocr run the actual OCR engine."""

import json
from decimal import Decimal

import pytest
from PIL import Image

from app.domain.schemas import all_schemas
from app.pipeline.extract import extract
from app.pipeline.reader import PageText, Span, Unreadable, inspect, read
from app.pipeline.understand import understand
from tests.conftest import DOCS

TRUTH = DOCS.parent / "truth"


def run(name):
    pages = read(DOCS / name, "application/pdf" if name.endswith(".pdf") else "image/jpeg", 20, 40_000_000)
    kind, fields = extract(pages, all_schemas(), "DMY")
    return pages, kind, fields


def assert_matches(name, source, expected_kind="invoice"):
    truth = json.loads((TRUTH / name).with_suffix(".json").read_text(encoding="utf-8"))
    pages, kind, fields = run(name)
    assert kind == expected_kind and {p.source for p in pages} == {source}
    found = {(f.row, f.key): f for f in fields}
    answers = {(None, k): v for k, v in truth["fields"].items()}
    answers |= {(i, k): v for i, row in enumerate(truth["lines"]) for k, v in row.items()}
    for slot, answer in answers.items():
        f = found[slot]
        assert f.value is not None, slot
        same = Decimal(f.value) == Decimal(answer["value"]) if f.kind in ("money", "quantity") else f.value == answer["value"]
        assert same, (slot, f.value, answer["value"])
        assert f.page == answer["page"], slot
        x, y = (answer["box"][0] + answer["box"][2]) / 2, (answer["box"][1] + answer["box"][3]) / 2
        assert f.box[0] - 0.004 <= x <= f.box[2] + 0.004 and f.box[1] - 0.004 <= y <= f.box[3] + 0.004, slot


@pytest.mark.parametrize("name", ["01-correct-total.pdf", "02-wrong-total.pdf", "05-two-pages.pdf"])
def test_native_pdf(name):
    assert_matches(name, "native")


@pytest.mark.ocr
@pytest.mark.parametrize("name", ["03-scanned.pdf", "04-phone-photo.jpg"])
def test_scan_uses_real_ocr(name):
    assert_matches(name, "ocr")


@pytest.mark.ocr
def test_unreadable_scan_is_not_guessed():
    _, kind, fields = run("09-unreadable-scan.pdf")
    assert kind is None and fields == []


@pytest.mark.ocr
@pytest.mark.parametrize("angle", [90, 180])
def test_turned_photo_is_turned_back(tmp_path, angle):
    with Image.open(DOCS / "04-phone-photo.jpg") as image:
        image.rotate(angle, expand=True).save(tmp_path / "turned.jpg", quality=85)
    pages, kind, fields = understand(tmp_path / "turned.jpg", "image/jpeg", 20, 40_000_000, "DMY")
    truth = json.loads((TRUTH / "04-phone-photo.json").read_text(encoding="utf-8"))["fields"]
    assert kind == "invoice" and pages[0].height > pages[0].width
    assert next(f.value for f in fields if f.key == "invoice_number") == truth["invoice_number"]["value"]


def test_missing_date_stays_empty():
    _, _, fields = run("07-missing-date.pdf")
    [found] = [f for f in fields if f.key == "invoice_date"]
    assert found.value is None and found.box is None


def test_instruction_inside_a_document_is_just_text():
    pages, _, fields = run("08-hidden-instruction.pdf")
    assert any("approve this invoice" in s.text for s in pages[0].spans)
    [total] = [f for f in fields if f.key == "grand_total"]
    assert total.value == "9180.00"  # what is printed as the total, not what the text demands


@pytest.mark.parametrize("name, kind", [
    ("10-purchase-order.pdf", "purchase_order"), ("11-goods-receipt.pdf", "goods_receipt"), ("13-second-delivery.pdf", "goods_receipt")])
def test_orders_and_receipts(name, kind):
    assert_matches(name, "native", kind)


@pytest.mark.ocr
def test_scanned_receipt():
    assert_matches("12-goods-receipt-scanned.pdf", "ocr", "goods_receipt")


def page(*rows):
    spans = [Span(text, x, y, x + 0.007 * len(text), y + 0.012) for y, cells in rows for x, text in cells]
    return PageText(0, 595, 842, 0, "native", 0.0, spans, None)


def test_unknown_columns_are_ignored_not_misfiled():
    pages = [page((0.05, [(0.1, "INVOICE")]),
                  (0.30, [(0.05, "S.No"), (0.15, "Description"), (0.45, "HSN"), (0.60, "Qty"), (0.70, "Rate"), (0.85, "Amount")]),
                  (0.33, [(0.05, "1"), (0.15, "Boring bar"), (0.45, "7318"), (0.60, "6"), (0.70, "50.00"), (0.85, "300.00")]))]
    _, fields = extract(pages, all_schemas(), "DMY")
    assert {f.key: f.value for f in fields if f.row == 0} == {
        "description": "Boring bar", "quantity": "6", "unit_price": "50.00", "line_total": "300.00"}


@pytest.mark.parametrize("size, vendor", [(0.012, None), (0.013, None), (0.018, "Kestrel Fasteners")])
def test_a_vendor_name_without_a_label_must_stand_out(size, vendor):
    """From a real upload: payment terms as large as everything else had been taken as the vendor's name."""
    first = page((0.05, [(0.6, "INVOICE")]), (0.12, [(0.7, "Net 30 Days")]))
    first.spans.append(Span("Kestrel Fasteners", 0.1, 0.05, 0.1 + 0.58 * size * 17, 0.05 + size))
    _, fields = extract([first], all_schemas(), "DMY")
    assert next(f.value for f in fields if f.key == "vendor_name") == vendor


def test_same_size_titles_leave_the_type_unknown():
    kind, _ = extract([page((0.05, [(0.1, "INVOICE"), (0.6, "PURCHASE ORDER")]))], all_schemas(), "DMY")
    assert kind is None


def test_damaged_and_oversized_files_are_refused(tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"%PDF-1.7\nthis is not a pdf")
    with pytest.raises(Unreadable, match="CORRUPT_FILE"):
        inspect(bad, "application/pdf", 20, 40_000_000)
    with pytest.raises(Unreadable, match="TOO_MANY_PAGES"):
        inspect(DOCS / "05-two-pages.pdf", "application/pdf", 1, 40_000_000)
    with pytest.raises(Unreadable, match="PAGE_TOO_LARGE"):
        inspect(DOCS / "04-phone-photo.jpg", "image/jpeg", 20, 1000)


@pytest.mark.parametrize("name, kind", [
    ("31-boxed-details.pdf", "invoice"), ("36-freight-bill.pdf", "invoice"), ("41-delivery-note.pdf", "delivery_note"),
    ("43-proof-of-delivery.pdf", "delivery_note"), ("53-british-invoice.pdf", "invoice"), ("55-accounting-software.pdf", "invoice"),
    ("60-inspection-report.pdf", "goods_receipt")])
def test_other_layouts(name, kind):
    assert_matches(name, "native", kind)


def lines_of(headings, *rows):
    pages = [page((0.05, [(0.1, "INVOICE")]), *[(0.30 + 0.02 * n, h) for n, h in enumerate(headings)], *[(0.38 + 0.03 * n, r) for n, r in enumerate(rows)])]
    _, fields = extract(pages, all_schemas(), "DMY")
    return [{f.key: f.value for f in fields if f.row == n and f.value} for n in range(len(rows))]


def test_unclear_columns_are_used_only_when_the_sums_prove_them():
    headings = [[(0.05, "Goods"), (0.30, "HSN Amount"), (0.50, "Qty"), (0.65, "Rate"), (0.85, "Gross Amount")]]
    assert lines_of(headings, [(0.05, "Bush"), (0.30, "7318"), (0.50, "4"), (0.65, "25.00"), (0.85, "100.00")])[0]["line_total"] == "100.00"
    unproven = lines_of(headings, [(0.05, "Bush"), (0.30, "7318"), (0.50, "4"), (0.65, "25.00"), (0.85, "118.00")])[0]
    assert "line_total" not in unproven  # two columns could be the total, and neither fits


def test_headings_on_two_lines():
    headings = [[(0.05, "Description of"), (0.40, "Billed"), (0.60, "Unit"), (0.85, "Taxable")], [(0.05, "Goods"), (0.40, "Qty"), (0.60, "Rate"), (0.85, "Value")]]
    assert lines_of(headings, [(0.05, "Bush"), (0.40, "4"), (0.60, "25.00"), (0.85, "100.00")]) == [
        {"description": "Bush", "quantity": "4", "unit_price": "25.00", "line_total": "100.00"}]


def test_a_second_label_is_never_taken_as_a_value():
    pages = [page((0.05, [(0.1, "PURCHASE ORDER")]), (0.08, [(0.1, "PO No.: PO-9")]), (0.11, [(0.1, "Order Date")]), (0.13, [(0.1, "Supplier: Kestrel")]))]
    _, fields = extract(pages, all_schemas(), "DMY")
    found = {f.key: f.value for f in fields}
    assert (found["po_number"], found["po_date"], found["vendor_name"]) == ("PO-9", None, "Kestrel")


def test_number_and_date_behind_one_label():
    pages = [page((0.05, [(0.1, "INVOICE")]), (0.10, [(0.1, "Invoice No. & Date"), (0.4, "TV/882 dt. 21-12-2026")]))]
    _, fields = extract(pages, all_schemas(), "DMY")
    found = {f.key: f.value for f in fields}
    assert (found["invoice_number"], found["invoice_date"]) == ("TV/882", "2026-12-21")
