import csv
import io
import zipfile
from datetime import date

import openpyxl
import pytest

from app.domain.excel_import import ExcelConversion, xlsx_to_csv_text


def _build_xlsx_bytes(workbook: openpyxl.Workbook) -> bytes:
    """Serialize an openpyxl workbook to bytes."""
    bio = io.BytesIO()
    workbook.save(bio)
    return bio.getvalue()


def _make_macro_enabled_xlsx() -> bytes:
    """Create a minimal .xlsm-like zip containing xl/vbaProject.bin."""
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w", zipfile.ZIP_DEFLATED) as z:
        # Minimal valid xlsx structure plus the macro marker
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("_rels/.rels", "<Relationships/>")
        z.writestr("xl/workbook.xml", "<workbook/>")
        z.writestr("xl/vbaProject.bin", b"VBA")
    return bio.getvalue()


class TestXlsxToCsvText:
    def test_basic_conversion_dates_ints_booleans(self) -> None:
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Sales"
        ws.append(["Date", "Quantity", "IsActive"])
        ws.append([date(2024, 1, 1), 10, True])
        ws.append([date(2024, 1, 2), 20, False])

        data = _build_xlsx_bytes(wb)
        result: ExcelConversion = xlsx_to_csv_text(data)

        expected_csv = "Date,Quantity,IsActive\n2024-01-01,10,true\n2024-01-02,20,false\n"
        assert result.csv_text == expected_csv
        assert result.warnings == []

    def test_formula_without_cached_value_becomes_empty_and_warns(self) -> None:
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["Value"])
        # Write a formula without a cached value: set the cell's value to the formula string
        # and data_type to 'f'. In openpyxl, when saving with data_only=False (default),
        # the formula is stored. When we later load with data_only=True, the cached value is None.
        cell = ws.cell(row=2, column=1, value="=1+1")
        cell.data_type = "f"

        data = _build_xlsx_bytes(wb)
        result = xlsx_to_csv_text(data)

        # The formula cell has no cached value -> empty string in CSV
        assert list(csv.reader(io.StringIO(result.csv_text))) == [["Value"], [""]]
        assert any("formula without cached value" in w.lower() for w in result.warnings)

    def test_macro_enabled_workbook_rejected(self) -> None:
        data = _make_macro_enabled_xlsx()
        with pytest.raises(ValueError, match="macro-enabled workbooks are not accepted"):
            xlsx_to_csv_text(data)

    def test_non_zip_input_rejected(self) -> None:
        with pytest.raises(ValueError, match="not a valid zip archive"):
            xlsx_to_csv_text(b"not a zip file")

    def test_max_rows_exceeded_rejected(self) -> None:
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["Col"])
        # max_rows default is 200_000; we'll set a tiny limit for the test
        for _ in range(5):
            ws.append([1])

        data = _build_xlsx_bytes(wb)
        with pytest.raises(ValueError, match="more than 3 rows"):
            xlsx_to_csv_text(data, max_rows=3)  # header + 2 rows allowed, we have 5 data rows

    def test_sheet_selection_by_name(self) -> None:
        wb = openpyxl.Workbook()
        ws1 = wb.active
        ws1.title = "Sheet1"
        ws1.append(["A"])
        ws1.append([1])

        ws2 = wb.create_sheet("Sheet2")
        ws2.append(["B"])
        ws2.append([2])

        data = _build_xlsx_bytes(wb)
        result = xlsx_to_csv_text(data, sheet="Sheet2")

        assert result.csv_text == "B\n2\n"
        assert result.warnings == ['Only the sheet "Sheet2" was read. Not read: Sheet1. Import each other sheet as a file of its own.']

    def test_sheet_not_found_raises(self) -> None:
        wb = openpyxl.Workbook()
        wb.active.append(["A"])
        data = _build_xlsx_bytes(wb)
        with pytest.raises(ValueError, match="sheet 'Missing' not found"):
            xlsx_to_csv_text(data, sheet="Missing")

    def test_max_bytes_exceeded_rejected(self) -> None:
        # Create a workbook that serializes to more than max_bytes
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["Data"])
        # Add many rows to exceed a tiny byte limit
        for i in range(1000):
            ws.append([f"long-text-{i}" * 100])

        data = _build_xlsx_bytes(wb)
        with pytest.raises(ValueError, match="file size exceeds limit"):
            xlsx_to_csv_text(data, max_bytes=1000)

    def test_numbers_keep_value_ints_without_point_zero(self) -> None:
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["Int", "Float"])
        ws.append([42, 3.14])
        ws.append([100, 2.0])  # xlsx stores 2.0 as the number 2; integers print without .0

        data = _build_xlsx_bytes(wb)
        result = xlsx_to_csv_text(data)

        # Integers without decimal point, floats with decimal point
        assert result.csv_text == "Int,Float\n42,3.14\n100,2\n"

    def test_empty_workbook_returns_header_only(self) -> None:
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["A", "B"])
        data = _build_xlsx_bytes(wb)
        result = xlsx_to_csv_text(data)
        assert result.csv_text == "A,B\n"

    def test_multiple_warnings_collected(self) -> None:
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["Formula", "Value"])
        # Two formula cells without cached values
        for row in (2, 3):
            cell = ws.cell(row=row, column=1, value="=SUM(A1)")
            cell.data_type = "f"
            ws.cell(row=row, column=2, value=row)

        data = _build_xlsx_bytes(wb)
        result = xlsx_to_csv_text(data)

        assert result.csv_text == "Formula,Value\n,2\n,3\n"
        assert len(result.warnings) == 2
        for w in result.warnings:
            assert "formula without cached value" in w.lower()


def _with_part(name: str, content: bytes) -> bytes:
    data = io.BytesIO(_build_xlsx_bytes(openpyxl.Workbook()))
    with zipfile.ZipFile(data, "a", zipfile.ZIP_DEFLATED) as z:
        z.writestr(name, content)
    return data.getvalue()


def test_hostile_workbooks_are_refused():
    with pytest.raises(ValueError, match="macro"):
        xlsx_to_csv_text(_with_part("xl/VBAProject.BIN", b"x"))
    with pytest.raises(ValueError, match="too large when unpacked"):
        xlsx_to_csv_text(_with_part("xl/media/a.bin", b"0" * 6_000_000), max_bytes=1_000_000)
    wide = openpyxl.Workbook()
    wide.active.append(["x"] * 101)
    with pytest.raises(ValueError, match="columns"):
        xlsx_to_csv_text(_build_xlsx_bytes(wide))
    repeated = openpyxl.Workbook()
    for _ in range(100):
        repeated.active.append(["x" * 30_000])  # stored once in the file, written for every cell
    with pytest.raises(ValueError, match="sheet is too large"):
        xlsx_to_csv_text(_build_xlsx_bytes(repeated), max_bytes=1_000_000)


def test_xml_entities_are_refused():
    plain = _build_xlsx_bytes(openpyxl.Workbook())
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(plain)) as source, zipfile.ZipFile(out, "w") as target:
        for name in source.namelist():
            content = source.read(name)
            if name == "xl/workbook.xml":
                content = b'<!DOCTYPE x [<!ENTITY a "aaaa">]>' + content
            target.writestr(name, content)
    with pytest.raises(ValueError, match="failed to load"):
        xlsx_to_csv_text(out.getvalue())


def test_formula_warnings_are_limited():
    book = openpyxl.Workbook()
    for _ in range(301):
        book.active.append(["=A1"])
    warnings = xlsx_to_csv_text(_build_xlsx_bytes(book)).warnings
    assert len(warnings) == 101 and warnings[-1].startswith("200 more")


def test_one_row_cannot_multiply_a_long_text():
    """One shared text is stored once and used by 100 cells. openpyxl does not write such files, so this one is changed by hand."""
    book = openpyxl.Workbook()
    book.active.append(["MARKER"] * 100)
    kind = b"application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"
    space = b"http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    changes = {
        "xl/worksheets/sheet1.xml": (b't="inlineStr"><is><t>MARKER</t></is>', b't="s"><v>0</v>'),
        "[Content_Types].xml": (b"</Types>", b'<Override PartName="/xl/sharedStrings.xml" ContentType="' + kind + b'"/></Types>'),
    }
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(_build_xlsx_bytes(book))) as source, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target:
        for name in source.namelist():
            target.writestr(name, source.read(name).replace(*changes[name]) if name in changes else source.read(name))
        target.writestr("xl/sharedStrings.xml", b'<sst xmlns="' + space + b'"><si><t>' + b"x" * 5_000_000 + b"</t></si></sst>")
    with pytest.raises(ValueError, match="more than 32767 characters"):
        xlsx_to_csv_text(out.getvalue())


def test_cells_that_are_only_formatted_do_not_count() -> None:
    """Excel keeps cleared cells with a format. They used to appear as rows without values and columns without a name.

    Empty rows stay empty lines, so that a message names the row that Excel shows.
    """
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["A", "B"])
    ws.append([1, None])
    for cell in ("D1", "D2", "A3", "B4"):
        ws[cell].font = openpyxl.styles.Font(bold=True)
    ws["A5"] = 2
    assert xlsx_to_csv_text(_build_xlsx_bytes(wb)).csv_text == "A,B\n1,\n\n\n2,\n"


def test_a_value_beyond_the_header_is_kept_so_that_the_row_is_refused() -> None:
    wb = openpyxl.Workbook()
    wb.active.append(["A", None])
    wb.active.append([1, 2])
    assert xlsx_to_csv_text(_build_xlsx_bytes(wb)).csv_text == "A\n1,2\n"
