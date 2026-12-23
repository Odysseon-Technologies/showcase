import pytest
from datetime import date, timedelta
import hashlib
from decimal import Decimal
from app.domain.imports import validate_csv, neutralise_for_export

# Helper to create a simple CSV text for each kind
SALES_CSV = """date,sku_code,location_code,quantity_sold,stockout_flag,promotion,unit_price
2026-09-01,SKU-001,WH-01,12,false,false,45.00
"""

INVENTORY_CSV = """as_of,sku_code,location_code,on_hand,reserved
2026-12-01,SKU-001,WH-01,20,4
"""

SUPPLIER_ITEMS_CSV = """supplier_code,sku_code,lead_time_days,min_order_qty,pack_qty,unit_cost,currency
SUP-01,SKU-001,5,12,6,28.00,INR
"""

OPEN_PURCHASE_ORDERS_CSV = """po_number,line_number,sku_code,location_code,qty_open,expected_arrival,status
PO-1001,1,SKU-001,WH-01,12,2026-12-03,open
"""

KNOWN_SKUS = {"SKU-001"}
KNOWN_LOCATIONS = {"WH-01"}
TODAY = date(2026, 12, 1)


def test_valid_sales_row():
    report = validate_csv("sales", SALES_CSV, KNOWN_SKUS, KNOWN_LOCATIONS, TODAY)
    assert report.kind == "sales"
    assert report.rows_total == 1
    assert report.rows_valid == 1
    assert report.errors == []
    assert len(report.valid_rows) == 1
    row = report.valid_rows[0]
    assert row["date"] == date(2026, 9, 1)
    assert row["sku_code"] == "SKU-001"
    assert row["location_code"] == "WH-01"
    assert row["quantity_sold"] == 12
    assert row["stockout_flag"] is False
    assert row["promotion"] is False
    assert row["unit_price"] == 45.00


def test_valid_inventory_row():
    report = validate_csv("inventory", INVENTORY_CSV, KNOWN_SKUS, KNOWN_LOCATIONS, TODAY)
    assert report.kind == "inventory"
    assert report.rows_total == 1
    assert report.rows_valid == 1
    assert report.errors == []
    row = report.valid_rows[0]
    assert row["as_of"] == date(2026, 12, 1)
    assert row["sku_code"] == "SKU-001"
    assert row["location_code"] == "WH-01"
    assert row["on_hand"] == 20
    assert row["reserved"] == 4


def test_valid_supplier_items_row():
    report = validate_csv("supplier_items", SUPPLIER_ITEMS_CSV, KNOWN_SKUS, KNOWN_LOCATIONS, TODAY)
    assert report.kind == "supplier_items"
    assert report.rows_total == 1
    assert report.rows_valid == 1
    assert report.errors == []
    row = report.valid_rows[0]
    assert row["supplier_code"] == "SUP-01"
    assert row["sku_code"] == "SKU-001"
    assert row["lead_time_days"] == 5
    assert row["min_order_qty"] == 12
    assert row["pack_qty"] == 6
    assert row["unit_cost"] == 28.00
    assert row["currency"] == "INR"


def test_valid_open_purchase_orders_row():
    report = validate_csv("open_purchase_orders", OPEN_PURCHASE_ORDERS_CSV, KNOWN_SKUS, KNOWN_LOCATIONS, TODAY)
    assert report.kind == "open_purchase_orders"
    assert report.rows_total == 1
    assert report.rows_valid == 1
    assert report.errors == []
    row = report.valid_rows[0]
    assert row["po_number"] == "PO-1001"
    assert row["line_number"] == 1
    assert row["sku_code"] == "SKU-001"
    assert row["location_code"] == "WH-01"
    assert row["qty_open"] == 12
    assert row["expected_arrival"] == date(2026, 12, 3)
    assert row["status"] == "open"


def sales(*rows):
    head = "date,sku_code,location_code,quantity_sold,stockout_flag,promotion,unit_price\n"
    return validate_csv("sales", head + "".join(f"2026-09-01,SKU-001,WH-01,{r}\n" for r in rows), KNOWN_SKUS, KNOWN_LOCATIONS, TODAY)


def test_sales_rows_of_one_day_are_added_up():
    report = sales("12,false,false,45.00", "4,true,false,49.00", "3,false,true,")
    assert (report.rows_total, report.rows_valid, report.errors, len(report.valid_rows)) == (3, 3, [], 1)
    day = report.valid_rows[0]
    assert (day["quantity_sold"], day["stockout_flag"], day["promotion"], day["unit_price"]) == (19, True, True, Decimal("46.00"))
    assert len(report.notes) == 1 and report.notes[0].startswith("Rows that share their SKU, location and day with another row: 3.")


def test_exact_copies_are_added_up_but_pointed_out():
    report = sales("5,false,false,1.00", "5,false,false,1.00")
    assert report.valid_rows[0]["quantity_sold"] == 10
    assert report.notes[1].startswith("Exact copies among them: 1.")


def test_returns_do_not_lower_demand():
    report = sales("9,false,false,1.00", "-3,false,false,1.00")
    assert (report.rows_valid, report.valid_rows[0]["quantity_sold"], report.unread_rows) == (2, 9, 0)
    assert "returns" in report.notes[0]


def test_a_file_with_returns_only_is_refused():
    report = sales("-5,false,false,45.00")
    assert (report.rows_total, report.rows_valid, report.valid_rows) == (1, 0, [])
    assert [e.code for e in report.errors] == ["only_returns"]


def test_a_day_with_a_refused_row_is_refused_as_a_whole():
    report = sales("9,false,false,1.00", "many,false,false,1.00")
    assert (report.rows_valid, report.valid_rows, report.unread_rows) == (0, [], 2)
    assert {e.code for e in report.errors} == {"incomplete_day", "invalid_integer"}


def test_a_day_that_adds_up_beyond_the_limit_is_refused():
    report = sales("1000000000,false,false,1.00", "1,false,false,1.00")
    assert report.rows_valid == 0 and {e.code for e in report.errors} == {"quantity_too_large"}


def test_unknown_sku_and_location():
    csv = """date,sku_code,location_code,quantity_sold,stockout_flag,promotion,unit_price
2026-09-01,UNKNOWN-SKU,WH-01,12,false,false,45.00
2026-09-01,SKU-001,UNKNOWN-LOC,12,false,false,45.00
"""
    report = validate_csv("sales", csv, KNOWN_SKUS, KNOWN_LOCATIONS, TODAY)
    assert report.rows_total == 2
    assert report.rows_valid == 0
    assert len(report.errors) == 2
    codes = {err.code for err in report.errors}
    assert "unknown_sku" in codes
    assert "unknown_location" in codes


def test_bad_date_and_future_sales_date():
    # Bad date format
    csv_bad = """date,sku_code,location_code,quantity_sold,stockout_flag,promotion,unit_price
01-09-2026,SKU-001,WH-01,12,false,false,45.00
"""
    report = validate_csv("sales", csv_bad, KNOWN_SKUS, KNOWN_LOCATIONS, TODAY)
    assert report.rows_total == 1
    assert report.rows_valid == 0
    assert any(err.code == "ambiguous_date" for err in report.errors)

    # Future sales date (after today)
    future = TODAY + timedelta(days=10)
    csv_future = f"""date,sku_code,location_code,quantity_sold,stockout_flag,promotion,unit_price
{future.isoformat()},SKU-001,WH-01,12,false,false,45.00
"""
    report = validate_csv("sales", csv_future, KNOWN_SKUS, KNOWN_LOCATIONS, TODAY)
    assert report.rows_total == 1
    assert report.rows_valid == 0
    assert any(err.code == "future_date" for err in report.errors)


def test_currency_lowercase_rejected():
    csv = """supplier_code,sku_code,lead_time_days,min_order_qty,pack_qty,unit_cost,currency
SUP-01,SKU-001,5,12,6,28.00,inr
"""
    report = validate_csv("supplier_items", csv, KNOWN_SKUS, KNOWN_LOCATIONS, TODAY)
    assert report.rows_total == 1
    assert report.rows_valid == 0
    assert any(err.code == "invalid_currency" for err in report.errors)


def test_lead_time_too_high():
    csv = """supplier_code,sku_code,lead_time_days,min_order_qty,pack_qty,unit_cost,currency
SUP-01,SKU-001,400,12,6,28.00,INR
"""
    report = validate_csv("supplier_items", csv, KNOWN_SKUS, KNOWN_LOCATIONS, TODAY)
    assert report.rows_total == 1
    assert report.rows_valid == 0
    assert any(err.code == "invalid_lead_time" for err in report.errors)


def test_explicit_zero_quantity_accepted():
    csv = """date,sku_code,location_code,quantity_sold,stockout_flag,promotion,unit_price
2026-09-01,SKU-001,WH-01,0,false,false,45.00
"""
    report = validate_csv("sales", csv, KNOWN_SKUS, KNOWN_LOCATIONS, TODAY)
    assert report.rows_total == 1
    assert report.rows_valid == 1
    assert report.errors == []
    assert report.valid_rows[0]["quantity_sold"] == 0


def test_missing_header_column():
    csv = """date,sku_code,location_code,stockout_flag,promotion,unit_price
2026-09-01,SKU-001,WH-01,false,false,45.00
"""
    report = validate_csv("sales", csv, KNOWN_SKUS, KNOWN_LOCATIONS, TODAY)
    assert report.rows_total == 0
    assert report.rows_valid == 0
    assert any(err.code == "missing_columns" for err in report.errors)


def test_formula_injection_rejected():
    csv = """date,sku_code,location_code,quantity_sold,stockout_flag,promotion,unit_price
2026-09-01,SKU-001,WH-01,=HYPERLINK(1),false,false,45.00
"""
    report = validate_csv("sales", csv, KNOWN_SKUS, KNOWN_LOCATIONS, TODAY)
    assert report.rows_total == 1
    assert report.rows_valid == 0
    assert any(err.code == "formula_injection" for err in report.errors)
    # Ensure negative number is not flagged as formula injection
    csv_neg = """date,sku_code,location_code,quantity_sold,stockout_flag,promotion,unit_price
2026-09-01,SKU-001,WH-01,-5,false,false,45.00
"""
    report = validate_csv("sales", csv_neg, KNOWN_SKUS, KNOWN_LOCATIONS, TODAY)
    assert [err.code for err in report.errors] == ["only_returns"]
    assert not any(err.code == "formula_injection" for err in report.errors)


def test_a_name_may_start_with_a_sign_but_not_with_a_formula():
    def codes(name):
        report = validate_csv("skus", f"sku_code,name,category,unit\nS1,{name},Packs,unit\n", set(), set(), TODAY)
        return [e.code for e in report.errors]

    assert codes("+100 ml pack") == codes("-18C gel pack") == []
    assert codes("=1+1") == codes("@SUM(A1)") == ["formula_injection"]
    report = validate_csv("skus", "sku_code,name,category,unit\n+S-1,Bolt,Packs,unit\n", set(), set(), TODAY)
    assert [e.code for e in report.errors] == ["formula_injection"]  # codes reach the export


def test_neutralise_for_export():
    assert neutralise_for_export("=1+1") == "'=1+1"
    assert neutralise_for_export("+1+1") == "'+1+1"
    assert neutralise_for_export("-1+1") == "'-1+1"
    assert neutralise_for_export("@SUM") == "'@SUM"
    assert neutralise_for_export("\tvalue") == "'\tvalue"
    assert neutralise_for_export("\rvalue") == "'\rvalue"
    assert neutralise_for_export("abc") == "abc"
    assert neutralise_for_export("-5") == "-5"  # negative number not neutralised


def test_checksum_is_sha256_of_the_text():
    report = validate_csv("sales", SALES_CSV, KNOWN_SKUS, KNOWN_LOCATIONS, TODAY)
    assert report.checksum == hashlib.sha256(SALES_CSV.encode("utf-8")).hexdigest()
    changed = validate_csv("sales", SALES_CSV + "\n", KNOWN_SKUS, KNOWN_LOCATIONS, TODAY)
    assert changed.checksum != report.checksum


def test_negative_decimal_is_not_neutralised():
    assert neutralise_for_export("-5.50") == "-5.50"
    assert neutralise_for_export("-5+cmd") == "'-5+cmd"


@pytest.mark.parametrize("cell,code", [
    ("-5+1", "formula_injection"), ("=5", "formula_injection"), ("@5", "formula_injection"), ("-5", "only_returns"),
    ("1_000", "invalid_integer"), ("NaN", "invalid_integer"), ("9" * 5000, "quantity_too_large"), ("", "invalid_integer"),
])
def test_quantity_cells(cell, code):
    report = validate_csv("sales", SALES_CSV.replace(",12,", f",{cell},"), KNOWN_SKUS, KNOWN_LOCATIONS, TODAY)
    assert [e.code for e in report.errors] == [code]


@pytest.mark.parametrize("old,new,code", [
    ("28.00", "NaN", "invalid_decimal"), ("28.00", "Infinity", "invalid_decimal"), ("28.00", "1.234", "invalid_decimal"),
    (",6,", ",0,", "out_of_range"), ("SUP-01", "", "missing_value"), ("SUP-01", "a\x00b", "invalid_text"),
])
def test_supplier_cells(old, new, code):
    report = validate_csv("supplier_items", SUPPLIER_ITEMS_CSV.replace(old, new), KNOWN_SKUS, KNOWN_LOCATIONS, TODAY)
    assert [e.code for e in report.errors] == [code]


def test_money_is_exact_decimal():
    from decimal import Decimal

    row = validate_csv("supplier_items", SUPPLIER_ITEMS_CSV, KNOWN_SKUS, KNOWN_LOCATIONS, TODAY).valid_rows[0]
    assert isinstance(row["unit_cost"], Decimal)


def test_extra_column_and_broken_quote_are_reported():
    report = validate_csv("inventory", "as_of,sku_code,location_code,on_hand,reserved,note\n", KNOWN_SKUS, KNOWN_LOCATIONS, TODAY)
    assert [e.code for e in report.errors] == ["unexpected_columns"]
    report = validate_csv("inventory", INVENTORY_CSV + '2026-12-01,"SKU-0"01,WH-01,1,1\n', KNOWN_SKUS, KNOWN_LOCATIONS, TODAY)
    assert "malformed_csv" in [e.code for e in report.errors]


def test_a_cut_off_file_never_looks_complete():
    header = "date,sku_code,location_code,quantity_sold\n"
    sku, location = sorted(KNOWN_SKUS)[0], sorted(KNOWN_LOCATIONS)[0]
    report = validate_csv("sales", f'{header}2026-01-01,{sku},{location},2\n2026-01-02,"{sku},{location},3\n', KNOWN_SKUS, KNOWN_LOCATIONS, TODAY)
    assert (report.rows_total, report.rows_valid, report.unread_rows) == (2, 1, 1)
    assert "from row 3 on" in report.notes[0]


def test_a_file_without_rows_says_so():
    report = validate_csv("sales", "date,sku_code,location_code,quantity_sold\n", KNOWN_SKUS, KNOWN_LOCATIONS, TODAY)
    assert [(e.row, e.code) for e in report.errors] == [(0, "no_rows")]


def test_export_keeps_plain_negative_numbers_and_quotes_expressions():
    assert neutralise_for_export("-5.50") == "-5.50"
    assert neutralise_for_export("-5+1") == "'-5+1"


def test_size_and_date_limits(monkeypatch):
    from datetime import date

    from app.domain import imports

    def check(text):
        return imports.validate_csv("sales", "date,sku_code,location_code,quantity_sold,stockout_flag,promotion,unit_price\n" + text, {"S"}, {"L"}, date(2026, 9, 9))

    assert [e.code for e in check("0001-01-01,S,L,1,false,false,\n").errors] == ["date_out_of_range"]
    monkeypatch.setattr(imports, "MAX_ERRORS", 3)
    report = check("bad,S,L,1,false,false,\n" * 9)
    assert (len(report.errors), report.rows_total, report.rows_valid) == (3, 9, 0)
    monkeypatch.setattr(imports, "MAX_ROWS", 2)
    report = check("".join(f"2026-09-0{i},S,L,1,false,false,\n" for i in range(1, 5)))
    assert ([e.code for e in report.errors], report.valid_rows) == (["too_many_rows"], [])


def test_leading_zeros_do_not_turn_a_number_into_zero():
    from datetime import date

    from app.domain.imports import validate_csv

    def check(quantity):
        head = "date,sku_code,location_code,quantity_sold,stockout_flag,promotion,unit_price\n"
        report = validate_csv("sales", head + f"2026-09-01,S,L,{quantity},false,false,\n", {"S"}, {"L"}, date(2026, 9, 9))
        return [r["quantity_sold"] for r in report.valid_rows] or [e.code for e in report.errors]

    assert check("0" * 25 + "5") == [5]
    assert check("-" + "0" * 25 + "5") == ["only_returns"]
    assert check("9" * 5000) == ["quantity_too_large"]


def test_rows_of_empty_cells_are_blank_lines():
    report = validate_csv("locations", "location_code,name\nWH-1,Main\n,\n , \n", set(), set(), date(2026, 1, 1))
    assert (report.rows_total, report.rows_valid, report.errors) == (1, 1, [])
