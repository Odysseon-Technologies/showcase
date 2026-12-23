from __future__ import annotations

from datetime import date

import pytest

from app.domain.column_mapping import SYNONYMS, _normal, detect_delimiter, headers, remap, suggest
from app.domain.imports import KINDS, validate_csv


@pytest.mark.parametrize(("text", "expected"), [
    ("a,b,c\n", ","), ("a;b;c\n1,2;3,4;5\n", ";"), ("a\tb\n", "\t"), ("a|b|c\n", "|"), ("\ufeff\n\na;b\n", ";"),
    ('"a;b;c;d",e,f\n', ","), ("a;b,c\n", ","), ("single\n", ","), ("", ","),
])
def test_delimiter(text, expected):
    assert detect_delimiter(text) == expected


def test_names_come_before_synonyms_and_each_header_is_used_once():
    assert suggest(["Item Code", "SKU-Code", "Units Sold"], ["sku_code", "quantity_sold", "date"]) == {
        "sku_code": "SKU-Code", "quantity_sold": "Units Sold", "date": None}


def test_nothing_is_guessed():
    assert suggest(["Item Code", "Product Code"], ["sku_code"]) == {"sku_code": None}  # two candidates
    assert suggest(["Quantity", "Qty", "", "Prices"], ["quantity_sold", "qty_open", "unit_price"]) == dict.fromkeys(("quantity_sold", "qty_open", "unit_price"))


def test_synonyms_are_unique_and_cover_every_column():
    words = [w for column, more in SYNONYMS.items() for w in (column, *more)]
    assert len(words) == len(set(words)) and all(_normal(w) == w for w in words)
    assert {c for kind in KINDS.values() for c in kind.parsers} == set(SYNONYMS)


def test_cells_survive_unchanged():
    text = '\ufeffExtra;Item Code;Name\nx;007;"Bolt; 5,5 ""long""\nzinc"\n\n'
    assert headers(text, ";") == ["Extra", "Item Code", "Name"]
    assert remap(text, ";", {"name": "Name", "sku_code": "Item Code"}, 10) == 'name,sku_code\n"Bolt; 5,5 ""long""\nzinc",007\n\n'  # the empty row stays, so that rows keep their numbers


def test_a_row_with_missing_cells_is_still_reported():
    """Without its last cell the row has as many cells as there are mapped columns, which must not make it look right."""
    text = remap("a;Code;Name;Group;Unit\n1;S1;Bolt;Metal;each\n1;S2;Nut;Metal\n", ";",
                 {"sku_code": "Code", "name": "Name", "category": "Group", "unit": "Unit"}, 10)
    report = validate_csv("skus", text, set(), set(), date(2026, 1, 1))
    assert [r["sku_code"] for r in report.valid_rows] == ["S1"]
    assert [(e.row, e.code) for e in report.errors] == [(3, "row_length_mismatch")]


def test_a_file_with_too_many_rows_is_not_rewritten_to_its_end():
    assert remap("a\n" + "1\n" * 50, ",", {"name": "a"}, 3) == "name\n" + "1\n" * 4  # one too many, so that the check refuses it


@pytest.mark.parametrize(("text", "mapping"), [
    ("a,b\n", {"name": "c"}), ("a,a\n", {"name": "a"}), ("a,b\n", {"name": "a", "unit": "a"}), ('a,b\n"x"y,1\n', {"name": "a"}), ("", {"name": "a"}),
])
def test_what_cannot_be_read_is_refused(text, mapping):
    with pytest.raises(ValueError):
        remap(text, ",", mapping, 10)
