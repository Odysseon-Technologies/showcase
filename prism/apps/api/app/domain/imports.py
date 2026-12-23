"""Orders and receipts from a CSV file, such as an export from a purchasing system.

An order or receipt with any bad row is refused as a whole: half an order would give wrong answers later.
"""

import csv
import io
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal

from app.domain.matching import Item, Order, Receipt
from app.domain.normalize import compact, normalize

MAX_ROWS = 5000
ORDER_COLUMNS = ("supplier", "order_number", "currency", "item_code", "description", "quantity", "unit", "unit_price", "already_billed")
RECEIPT_COLUMNS = ("supplier", "order_number", "receipt_number", "received_date", "item_code", "description", "accepted", "rejected", "unit")
OPTIONAL = {"item_code", "unit", "already_billed", "rejected"}
KINDS = {"quantity": "quantity", "unit_price": "money", "already_billed": "quantity", "accepted": "quantity", "rejected": "quantity",
         "currency": "currency", "received_date": "date", "order_number": "reference", "receipt_number": "reference"}


class BadFile(Exception):
    pass


@dataclass
class Imported:
    kind: str  # "orders" or "receipts"
    records: list = field(default_factory=list)
    refused: list[dict] = field(default_factory=list)  # {"row", "reference", "reason"}
    updated: list[str] = field(default_factory=list)
    unchanged: int = 0

    def refuse(self, row: int, reference: str, reason: str) -> None:
        self.refused.append({"row": row, "reference": reference, "reason": reason})


def read_csv(data: bytes, date_order: str) -> Imported:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise BadFile("The file is not a UTF-8 text file. In Excel, save it as \"CSV UTF-8\".") from None
    if "\0" in text:
        raise BadFile("The file is not a text file.")
    try:
        rows = list(csv.reader(io.StringIO(text, newline=""), strict=True))
    except csv.Error:
        raise BadFile("The file is not a valid CSV file.") from None
    header = [compact_name(h) for h in rows[0]] if rows else []
    for kind, columns, build in (("receipts", RECEIPT_COLUMNS, _receipt), ("orders", ORDER_COLUMNS, _order)):
        if set(columns) - OPTIONAL <= set(header):
            break
    else:
        raise BadFile("The column names were not recognised. Orders need: " + ", ".join(c for c in ORDER_COLUMNS if c not in OPTIONAL)
                      + ". Receipts need: " + ", ".join(c for c in RECEIPT_COLUMNS if c not in OPTIONAL) + ".")
    if len(set(header)) != len(header):
        raise BadFile("A column name appears twice.")
    if len(rows) - 1 > MAX_ROWS:
        raise BadFile(f"The file has more than {MAX_ROWS} rows. Split it into smaller files.")
    return _group(kind, header, columns, rows[1:], build, date_order)


def compact_name(text: str) -> str:
    return text.strip().lower().replace(" ", "_")


def _group(kind: str, header: list[str], columns: tuple[str, ...], rows: list[list[str]], build: Callable, date_order: str) -> Imported:
    result = Imported(kind)
    number = "order_number" if kind == "orders" else "receipt_number"
    groups: dict[tuple[str, str], list[dict]] = {}
    bad: set[tuple[str, str]] = set()
    for position, cells in enumerate(rows, start=2):  # row 1 is the header, as in a spreadsheet
        if not any(c.strip() for c in cells):
            continue
        raw = {name: value.strip() for name, value in zip(header, cells)}
        key = (compact(raw.get("supplier", "")), compact(raw.get(number, "")))
        clean, reason = _clean(raw, columns, date_order) if len(cells) == len(header) else ({}, "has the wrong number of columns")
        if reason:
            bad.add(key)
            result.refuse(position, raw.get(number, ""), f"Row {position} {reason}.")
        groups.setdefault(key, []).append(clean)
    for key, lines in groups.items():
        if key in bad:
            continue
        shared = ("currency",) if kind == "orders" else ("order_number", "received_date")
        if any(len({compact(line[c]) for line in lines}) > 1 for c in shared):
            result.refuse(0, lines[0][number], f"Its rows disagree about the {' or '.join(shared).replace('_', ' ')}.")
            continue
        result.records.append(build(lines))
    return result


def _clean(raw: dict[str, str], columns: tuple[str, ...], date_order: str) -> tuple[dict, str | None]:
    clean = {}
    for name in columns:
        text = raw.get(name, "")
        label = name.replace("_", " ")
        if not text:
            if name not in OPTIONAL:
                return {}, f"has no {label}"
            clean[name] = None
            continue
        value = normalize(KINDS.get(name, "text"), text, date_order)
        if value is None or (KINDS.get(name) in ("quantity", "money") and Decimal(value) < 0):
            return {}, f"has a {label} that is not valid"
        clean[name] = value
    return clean, None


def _item(line: int, row: dict, quantity: str) -> Item:
    return Item(line, row["item_code"], row["description"], Decimal(row[quantity]), row["unit"],
                Decimal(row["unit_price"]) if "unit_price" in row else None,
                Decimal(row.get("already_billed") or 0), Decimal(row.get("rejected") or 0))


def _order(rows: list[dict]) -> Order:
    first = rows[0]
    return Order(first["supplier"], first["order_number"], first["currency"],
                 tuple(_item(i, row, "quantity") for i, row in enumerate(rows)))


def _receipt(rows: list[dict]) -> Receipt:
    first = rows[0]
    return Receipt(first["supplier"], first["receipt_number"], first["order_number"], first["received_date"],
                   tuple(_item(i, row, "accepted") for i, row in enumerate(rows)))
