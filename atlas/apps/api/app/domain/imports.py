"""CSV import validation. Pure functions: no database, and bad input is reported, never raised."""

from __future__ import annotations

import csv
import hashlib
import io
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from itertools import islice
from typing import Any

MAX_INT = 1_000_000_000  # fits the database integer type; anything larger is a data error


MAX_ROWS = 200_000
MAX_ERRORS = 5_000
FREE_TEXT = ("name", "category")  # may start with a sign, as in "+100 ml pack"; every export makes such text harmless


@dataclass
class RowError:
    row: int  # 1-based data row; 0 for a problem with the header
    column: str
    code: str
    message: str


@dataclass
class ValidationReport:
    kind: str
    rows_total: int
    rows_valid: int
    errors: list[RowError] = field(default_factory=list)
    valid_rows: list[dict[str, Any]] = field(default_factory=list)
    checksum: str = ""
    unread_rows: int = 0  # refused for anything but an unknown SKU or location: the file had something to say here
    notes: list[str] = field(default_factory=list)  # what was done with rows that are valid but not stored as they are


class CellError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class Context:
    known_skus: set[str]
    known_locations: set[str]
    today: date
    day_first: bool | None = None  # how the file writes dates such as 23/12/2026; None if that is not clear


Parser = Callable[[str, Context], Any]

_SIGNED_NUMBER = re.compile(r"[+-]?[0-9]+(\.[0-9]+)?")


def is_formula(cell: str) -> bool:
    """True when a spreadsheet would run the cell: a formula prefix on anything but a plain signed number."""
    return cell[:1] in ("=", "+", "-", "@", "\t", "\r") and not _SIGNED_NUMBER.fullmatch(cell)


def neutralise_for_export(value: str) -> str:
    """Prefix a single quote so a spreadsheet shows the cell as text."""
    return f"'{value}" if value and is_formula(value) else value


JOINERS = re.compile("[\u200c\u200d]")  # invisible, but part of the spelling in Hindi, Bengali and other scripts


def _text(max_length: int) -> Parser:
    def parse(cell: str, _: Context) -> str:
        cell = cell.replace("\u00a0", " ")  # the space that web pages and spreadsheets put between words
        if not cell:
            raise CellError("missing_value", "A value is required.")
        if len(cell) > max_length:
            raise CellError("too_long", f"Must be at most {max_length} characters.")
        if not JOINERS.sub("", cell).isprintable():
            raise CellError("invalid_text", "Contains control characters.")
        return cell

    return parse


def _integer(minimum: int = 0, maximum: int = MAX_INT, range_code: str = "out_of_range") -> Parser:
    def parse(cell: str, _: Context) -> int:
        if not re.fullmatch(r"[+-]?[0-9]+", cell):
            raise CellError("invalid_integer", "Must be a whole number.")
        digits = cell.lstrip("+-").lstrip("0")[:20] or "0"  # longer numbers are out of range either way
        value = -int(digits) if cell[0] == "-" else int(digits)
        if value < 0 and range_code == "out_of_range":
            raise CellError("negative_quantity", "Cannot be negative.")
        if not minimum <= value <= maximum:
            raise CellError(range_code, f"Must be between {minimum} and {maximum}.")
        return value

    return parse


def _optional_integer(cell: str, context: Context) -> int | None:
    return _integer()(cell, context) if cell else None


def _money(cell: str, _: Context) -> Decimal:
    if not re.fullmatch(r"[+-]?[0-9]{1,10}(\.[0-9]{1,2})?", cell):
        raise CellError("invalid_decimal", "Must be a decimal with at most 2 decimal places.")
    value = Decimal(cell)
    if value < 0:
        raise CellError("negative_quantity", "Cannot be negative.")
    return value


def _optional_money(cell: str, context: Context) -> Decimal | None:
    return _money(cell, context) if cell else None


_LOCAL_DATE = re.compile(r"([0-9]{1,2})([/.-])([0-9]{1,2})\2([0-9]{4})")
DATE_COLUMNS = ("date", "as_of", "expected_arrival")


def _is_date(year: str, month: str, day: str) -> bool:
    try:
        date(int(year), int(month), int(day))
    except ValueError:
        return False
    return True


def _day_comes_first(kind: ImportKind, text: str) -> bool | None:
    """How the file writes dates such as 23/12/2026. None if no date tells, or if two of them disagree: ATLAS does not guess.

    Only a date that exists in one order and not in the other tells. A typing error such as 05/99/2026 does not.
    """
    if not any(c in kind.parsers for c in DATE_COLUMNS) or not _LOCAL_DATE.search(text):
        return None
    day_first = month_first = False
    try:
        reader = csv.reader(io.StringIO(text.removeprefix("\ufeff"), newline=""), strict=True)
        header = next(reader, [])
        columns = [i for i, name in enumerate(header) if name.strip() in DATE_COLUMNS]
        for cells in islice(reader, 2 * MAX_ROWS):  # a file with more rows is refused anyway; empty ones do not count there
            for i in columns if len(cells) == len(header) else ():
                if (found := _LOCAL_DATE.fullmatch(cells[i].strip())):
                    first, second, year = found[1], found[3], found[4]
                    as_day, as_month = _is_date(year, second, first), _is_date(year, first, second)
                    day_first |= as_day and not as_month
                    month_first |= as_month and not as_day
    except csv.Error:
        pass  # reported when the rows are read
    return day_first if day_first != month_first else None


def _date(cell: str, context: Context) -> date:
    try:
        if found := _LOCAL_DATE.fullmatch(cell):
            real = _is_date(found[4], found[3], found[1]) or _is_date(found[4], found[1], found[3])
            if context.day_first is None and real:
                raise CellError("ambiguous_date", "The file does not show whether the day or the month comes first. Write dates as YYYY-MM-DD.")
            day, month = (found[1], found[3]) if context.day_first else (found[3], found[1])
            value = date(int(found[4]), int(month), int(day))
        elif re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", cell):
            value = date.fromisoformat(cell)
        else:
            raise ValueError
    except ValueError:
        raise CellError("invalid_date", "Must be a real date, such as 2026-12-23 or 23/12/2026.") from None
    if not 2000 <= value.year <= 2100:
        raise CellError("date_out_of_range", "The year must be between 2000 and 2100.")
    return value


def _past_date(cell: str, context: Context) -> date:
    value = _date(cell, context)
    if value > context.today:
        raise CellError("future_date", "Cannot be in the future.")
    return value


def _boolean(cell: str, _: Context) -> bool:
    if cell.lower() not in ("true", "false", "yes", "no", "1", "0"):
        raise CellError("invalid_boolean", "Must be true or false, yes or no, or 1 or 0.")
    return cell.lower() in ("true", "yes", "1")


def _currency(cell: str, _: Context) -> str:
    if not re.fullmatch(r"[A-Z]{3}", cell):
        raise CellError("invalid_currency", "Must be a three-letter uppercase currency code, such as INR.")
    return cell


def _known_sku(cell: str, context: Context) -> str:
    if cell not in context.known_skus:
        raise CellError("unknown_sku", "This SKU is not in the workspace. Import it in the SKU file first.")
    return cell


def _known_location(cell: str, context: Context) -> str:
    if cell not in context.known_locations:
        raise CellError("unknown_location", "This location is not in the workspace. Import it in the location file first.")
    return cell


def _po_status(cell: str, _: Context) -> str:
    if cell not in ("open", "closed", "cancelled"):
        raise CellError("invalid_status", "Must be open, closed or cancelled.")
    return cell


@dataclass(frozen=True)
class ImportKind:
    columns: dict[str, Parser]
    key: tuple[str, ...]
    optional: dict[str, Parser] = field(default_factory=dict)  # a file without one leaves the stored value alone

    @property
    def parsers(self) -> dict[str, Parser]:
        return {**self.columns, **self.optional}


KINDS: dict[str, ImportKind] = {
    "skus": ImportKind({"sku_code": _text(64), "name": _text(256), "category": _text(128), "unit": _text(16)}, ("sku_code",)),
    "locations": ImportKind({"location_code": _text(64), "name": _text(256)}, ("location_code",)),
    "supplier_items": ImportKind(
        {
            "supplier_code": _text(64),
            "sku_code": _known_sku,
            "lead_time_days": _integer(0, 365, "invalid_lead_time"),
            "min_order_qty": _integer(),
            "pack_qty": _integer(1),
            "unit_cost": _money,
            "currency": _currency,
        },
        ("supplier_code", "sku_code"),
        {"capacity_qty": _optional_integer},
    ),
    "sales": ImportKind(
        {
            "date": _past_date,
            "sku_code": _known_sku,
            "location_code": _known_location,
            "quantity_sold": _integer(-MAX_INT, MAX_INT, "quantity_too_large"),  # below zero: a return
        },
        ("date", "sku_code", "location_code"),
        {"stockout_flag": _boolean, "promotion": _boolean, "unit_price": _optional_money},
    ),
    "inventory": ImportKind(
        {
            "as_of": _past_date,
            "sku_code": _known_sku,
            "location_code": _known_location,
            "on_hand": _integer(),
            "reserved": _integer(),
        },
        ("as_of", "sku_code", "location_code"),
        {"unusable": _integer()},
    ),
    "open_purchase_orders": ImportKind(
        {
            "po_number": _text(64),
            "line_number": _integer(1),
            "sku_code": _known_sku,
            "location_code": _known_location,
            "qty_open": _integer(),
            "expected_arrival": _date,
            "status": _po_status,
        },
        ("po_number", "line_number"),
    ),
}


def _daily_sales(
    parsed: list[tuple[int, dict[str, Any]]], key_of: tuple[str, ...], incomplete: set[tuple[Any, ...]], report: ValidationReport,
    refuse: Callable[[int, str, str], None],
) -> int:
    """Add up the rows of a day into `report.valid_rows`, leave returns out, and return the number of accepted rows.

    A return comes back later than it was sold, so subtracting it would hide demand of another day. A day with a refused row
    is refused as a whole, because the sum of the others would be too low.
    """
    days: dict[tuple[Any, ...], list[tuple[int, dict[str, Any]]]] = {}
    for number, values in parsed:
        days.setdefault(tuple(values[c] for c in key_of), []).append((number, values))
    accepted = returns = added = copies = 0
    for key, rows in days.items():
        sold = [values for _, values in rows if values["quantity_sold"] >= 0]
        total = sum(v["quantity_sold"] for v in sold)
        if key in incomplete or total > MAX_INT:
            for number, _ in rows:
                if key in incomplete:
                    refuse(number, "incomplete_day", "Another row of this SKU, location and day was refused, so the day would be too low.")
                else:
                    refuse(number, "quantity_too_large", f"The rows of this day add up to more than {MAX_INT}.")
            continue
        accepted += len(rows)
        returns += len(rows) - len(sold)
        if not sold:
            continue
        day = dict(sold[0], quantity_sold=total)
        if len(sold) > 1:
            added += len(sold)
            copies += len(sold) - len({tuple(v.items()) for v in sold})
            for flag in ("stockout_flag", "promotion"):
                if flag in day:
                    day[flag] = any(v[flag] for v in sold)
            priced = [v for v in sold if v.get("unit_price") is not None and v["quantity_sold"]]
            if priced:  # the average price of a unit
                units = sum(v["quantity_sold"] for v in priced)
                day["unit_price"] = (sum((v["unit_price"] * v["quantity_sold"] for v in priced), Decimal(0)) / units).quantize(Decimal("0.01"))
        report.valid_rows.append(day)
    if added:
        report.notes.append(f"Rows that share their SKU, location and day with another row: {added:,}. They were added up to one total per day.")
    if copies:
        report.notes.append(f"Exact copies among them: {copies:,}. If the export repeats rows, remove them, "
                            "because the sales would be counted twice.")
    if returns:
        report.notes.append(f"Rows with a negative quantity, read as returns: {returns:,}. They do not lower demand and are not stored.")
    if returns and not report.valid_rows:
        refuse(0, "only_returns", "The file has no valid row with a sale.")
        return 0
    return accepted


def _finished(report: ValidationReport, unlisted: int) -> ValidationReport:
    report.errors.sort(key=lambda e: e.row)
    if unlisted:
        report.notes.append(f"The list below stops after {MAX_ERRORS:,} problems. Not listed: {unlisted:,}.")
    return report


def validate_csv(kind: str, text: str, known_skus: set[str], known_locations: set[str], today: date) -> ValidationReport:
    """Check every row and return all errors, the parsed valid rows and the sha256 of the text.

    Rows are numbered as a spreadsheet shows them: the column names are row 1, and empty rows count.
    """
    if kind not in KINDS:
        raise ValueError(f"Unsupported import kind: {kind}")
    spec = KINDS[kind]
    parsers = spec.parsers
    day_first = _day_comes_first(spec, text)
    context = Context(known_skus, known_locations, today, day_first)
    report = ValidationReport(kind, 0, 0, checksum=hashlib.sha256(text.encode("utf-8")).hexdigest())

    unlisted = 0

    def note(error: RowError) -> None:
        nonlocal unlisted
        if len(report.errors) < MAX_ERRORS:  # row counts stay exact; a wholly wrong file must not fill the memory
            report.errors.append(error)
        else:
            unlisted += 1

    reader = csv.reader(io.StringIO(text.removeprefix("\ufeff"), newline=""), strict=True)
    parsed: list[tuple[int, dict[str, Any]]] = []
    first_row_of_key: dict[tuple[Any, ...], int] = {}
    repeated: dict[tuple[Any, ...], list[int]] = {}
    unread: set[int] = set()
    incomplete: set[tuple[Any, ...]] = set()
    rows_found, row = 0, 1
    try:
        header = [cell.strip() for cell in next(reader, [])]
        missing = [c for c in spec.columns if c not in header]
        extra = [c for c in header if c not in parsers or header.count(c) > 1]
        if missing:
            report.errors.append(RowError(0, ",".join(missing), "missing_columns", f"Missing required columns: {', '.join(missing)}"))
        if extra:
            report.errors.append(RowError(0, ",".join(extra), "unexpected_columns", f"Unexpected or repeated columns: {', '.join(extra)}"))
        if report.errors:
            return report

        for cells in reader:
            row += 1
            if not any(cell.strip() for cell in cells):
                continue  # a blank line, or cells that a spreadsheet only formatted
            rows_found += 1
            if rows_found > MAX_ROWS:
                parsed.clear()
                incomplete.clear()
                repeated.clear()
                report.errors = [RowError(0, "", "too_many_rows", f"A file can hold at most {MAX_ROWS:,} rows. Split it.")]
                break
            if len(cells) != len(header):
                note(RowError(row, "", "row_length_mismatch", f"Expected {len(header)} cells, found {len(cells)}."))
                unread.add(row)
                continue
            values: dict[str, Any] = {}
            failed = False
            for column, raw in zip(header, cells):
                try:
                    signed_text = column in FREE_TEXT and raw.strip()[:1] in ("+", "-")
                    if (is_formula(raw) or is_formula(raw.strip())) and not signed_text:
                        raise CellError("formula_injection", "Cell starts like a spreadsheet formula.")
                    values[column] = parsers[column](raw.strip(), context)
                except CellError as error:
                    failed = True
                    if error.code not in ("unknown_sku", "unknown_location"):
                        unread.add(row)
                    note(RowError(row, column, error.code, error.message))
            if all(c in values for c in spec.key):
                key = tuple(values[c] for c in spec.key)
                if failed:
                    incomplete.add(key)
                if key in first_row_of_key:
                    repeated.setdefault(key, [first_row_of_key[key]]).append(row)
                else:
                    first_row_of_key[key] = row
            if not failed:
                parsed.append((row, values))
    except csv.Error as error:
        row, rows_found = row + 1, rows_found + 1  # the broken row counts as one with a problem; how many rows it swallowed cannot be known
        report.errors.append(RowError(row, "", "malformed_csv", f"The file cannot be read from this row on: {error}. Often a quotation mark is missing."))
        report.notes.append(f"The file cannot be read from row {row:,} on. Every row after it is missing here and is not counted.")
        unread.add(row)

    if day_first is not None:
        example = "23/12/2026" if day_first else "12/23/2026"
        report.notes.append(f"Dates are written like {example}, so the {'day' if day_first else 'month'} was read first.")
    report.rows_total = rows_found
    if rows_found == 0:
        report.errors.append(RowError(0, "", "no_rows", "The file has column names but no rows below them."))
    if kind == "sales":
        def refuse(number: int, code: str, message: str) -> None:
            note(RowError(number, "", code, message))
            unread.add(number)

        report.rows_valid = _daily_sales(parsed, spec.key, incomplete, report, refuse)
        report.unread_rows = len(unread)
        return _finished(report, unlisted)

    # Neither copy of a repeated key is trusted, so every copy is reported and none is imported.
    duplicate_rows: set[int] = set()
    for rows in repeated.values():
        listed = ", ".join(map(str, rows[:10])) + (" and more" if len(rows) > 10 else "")
        for number in rows:
            note(RowError(number, ",".join(spec.key), "duplicate_key", f"The same key appears in rows {listed}."))
        duplicate_rows.update(rows)
    report.unread_rows = len(unread | duplicate_rows)
    report.valid_rows = [values for number, values in parsed if number not in duplicate_rows]
    report.rows_valid = len(report.valid_rows)
    return _finished(report, unlisted)
