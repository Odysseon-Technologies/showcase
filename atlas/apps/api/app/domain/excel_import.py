"""Excel import utilities for converting XLSX to CSV with safety checks."""

from __future__ import annotations

import csv
import io
import zipfile
from dataclasses import dataclass
from datetime import date, datetime
from itertools import zip_longest

import openpyxl
from openpyxl.xml import DEFUSEDXML


if not DEFUSEDXML:  # without it, a few lines of nested XML entities can use up all memory
    raise RuntimeError("defusedxml must be installed to read workbooks")

MAX_PARTS = 1_000  # files inside the workbook
MAX_COLUMNS = 100
MAX_CELL = 32_767  # characters, the limit of Excel itself
MAX_WARNINGS = 100


@dataclass(frozen=True)
class ExcelConversion:
    """Result of converting an XLSX workbook to CSV text."""

    csv_text: str
    warnings: list[str]


def xlsx_to_csv_text(
    data: bytes,
    sheet: str | None = None,
    max_rows: int = 200_000,
    max_bytes: int = 20_000_000,
) -> ExcelConversion:
    """
    Convert an XLSX workbook to CSV text with safety validations.

    Args:
        data: Raw bytes of the XLSX file.
        sheet: Optional sheet name to convert. Defaults to the active sheet.
        max_rows: Maximum number of data rows (excluding header). Default 200,000.
        max_bytes: Maximum file size in bytes. Default 20 MB.

    Returns:
        ExcelConversion with csv_text and warnings list.

    Raises:
        ValueError: If the file is not a valid zip, is macro-enabled, exceeds size limits,
                    sheet not found, or row limit exceeded.
    """
    # Check file size limit first
    if len(data) > max_bytes:
        raise ValueError("file size exceeds limit")

    # Validate it's a zip archive and check for macro-enabled content
    try:
        with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
            # Check for macro-enabled workbook (vbaProject.bin presence)
            if any(name.lower().endswith("vbaproject.bin") for name in zf.namelist()):
                raise ValueError("macro-enabled workbooks are not accepted")
            # A small file can unpack to gigabytes; check the declared size before reading anything.
            # Python never unpacks a member beyond its declared size, so a false size cannot get past this.
            if len(zf.infolist()) > MAX_PARTS or sum(info.file_size for info in zf.infolist()) > 5 * max_bytes:
                raise ValueError("workbook is too large when unpacked")
    except zipfile.BadZipFile:
        raise ValueError("not a valid zip archive") from None

    # Load workbook with read_only and data_only to get cached values only
    # data_only=True means formulas are not evaluated, only cached values are read
    bio1 = io.BytesIO(data)
    wb = None
    try:
        wb = openpyxl.load_workbook(bio1, read_only=True, data_only=True)
    except Exception as e:
        raise ValueError(f"failed to load workbook: {e}") from e

    # Second read-only view with formulas as text: used only to tell "formula without cached value"
    # apart from a truly empty cell. Formulas are never evaluated.
    bio2 = io.BytesIO(data)
    wb_f = None
    try:
        wb_f = openpyxl.load_workbook(bio2, read_only=True, data_only=False)
    except Exception as e:
        wb.close()
        raise ValueError(f"failed to load workbook (formula view): {e}") from e

    try:
        # Select sheet
        if sheet is not None:
            if sheet not in wb.sheetnames:
                raise ValueError(f"sheet '{sheet}' not found")
            ws = wb[sheet]
            ws_f = wb_f[sheet]
        else:
            ws = wb.active
            ws_f = wb_f.active
            if ws is None or ws_f is None:
                raise ValueError("workbook has no sheets")

        # Convert to CSV
        out = io.StringIO()
        writer = csv.writer(out, lineterminator="\n")
        warnings: list[str] = []
        data_row_count = uncached = size = width = 0

        def write(cells: list[str]) -> None:
            """Check before writing: one long shared text can be repeated in every cell of a row."""
            nonlocal size
            if any(len(cell) > MAX_CELL for cell in cells):
                raise ValueError(f"a cell holds more than {MAX_CELL} characters")
            size += sum(len(cell.encode("utf-8", "replace")) + 1 for cell in cells)
            if size > max_bytes:
                raise ValueError("the sheet is too large")
            writer.writerow(cells)

        for row_idx, (row, row_f) in enumerate(zip(ws.iter_rows(values_only=True), ws_f.iter_rows(values_only=True)), start=1):
            if len(row) > MAX_COLUMNS or len(row_f) > MAX_COLUMNS:
                raise ValueError(f"more than {MAX_COLUMNS} columns")
            if row_idx == 1:
                # Header row - always write, but without the columns at its end that are only formatted
                width = max((i for i, v in enumerate(row, start=1) if v is not None), default=len(row))
                write([_value_to_csv(v) for v in row[:width]])
                continue
            if all(v is None for v in (*row, *row_f)):
                write([])  # only formatted; the empty line keeps the row numbers of the workbook
                continue

            # Data row - check limit before processing
            if data_row_count >= max_rows:
                raise ValueError(f"the sheet has more than {max_rows:,} rows. Split it")

            cells = []
            for col_idx, (value, raw) in enumerate(zip_longest(row, row_f), start=1):
                is_formula = isinstance(raw, str) and raw.startswith("=")
                if is_formula and value is None:
                    if len(warnings) < MAX_WARNINGS:
                        warnings.append(f"row {row_idx} column {col_idx}: formula without cached value; left empty")
                    uncached += 1
                    cells.append("")
                else:
                    cells.append(_value_to_csv(value))
            while len(cells) > width and not cells[-1]:
                cells.pop()
            write(cells)
            data_row_count += 1

        if uncached > len(warnings):
            warnings.append(f"{uncached - len(warnings)} more formulas without cached value; left empty")
        others = [s.title for s in wb.worksheets if s.title != ws.title
                  and any(v is not None for row in s.iter_rows(max_row=5, values_only=True) for v in row)]
        if others:
            warnings.append(f'Only the sheet "{ws.title}" was read. Not read: {", ".join(others)[:300]}. Import each other sheet as a file of its own.')
        csv_text = out.getvalue()
        return ExcelConversion(csv_text=csv_text, warnings=warnings)

    finally:
        wb.close()
        wb_f.close()


def _value_to_csv(value: object) -> str:
    """
    Convert a cached cell value to its CSV text representation.
    csv.writer handles quoting/escaping; we only normalize types.
    """
    # None/empty cells
    if value is None:
        return ""

    # Boolean values
    if isinstance(value, bool):
        return "true" if value else "false"

    # Date/datetime values
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()

    # Numeric values (int, float)
    if isinstance(value, (int, float)):
        # Output integers without .0
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        return str(value)

    # String values - return as-is, csv.writer will handle quoting
    return str(value)
