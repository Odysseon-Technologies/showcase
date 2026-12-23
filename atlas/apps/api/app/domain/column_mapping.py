"""Read files whose columns have other names or separators. Pure functions; a person confirms every suggestion."""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Iterator

DELIMITERS = ",;\t|"

# Common headers in exports of ERP, till and spreadsheet programs, already normalised. A word that could mean two of our
# columns ("code", "quantity", "available") is left out: a wrong suggestion is worse than none.
SYNONYMS: dict[str, tuple[str, ...]] = {
    "sku_code": ("sku", "sku_id", "sku_no", "sku_number", "item_code", "item_no", "item_number", "product_code", "article_number", "material_number"),
    "name": ("item_name", "product_name", "sku_name", "item_description", "product_description", "description"),
    "category": ("product_category", "item_category", "item_group", "product_group"),
    "unit": ("uom", "unit_of_measure", "base_unit", "sales_unit"),
    "location_code": ("location", "location_id", "warehouse", "warehouse_code", "store", "store_code", "site", "site_code", "branch", "outlet"),
    "supplier_code": ("supplier", "supplier_id", "vendor", "vendor_code", "vendor_id"),
    "lead_time_days": ("lead_time", "leadtime", "leadtime_days", "delivery_days"),
    "min_order_qty": ("moq", "minimum_order_qty", "minimum_order_quantity", "min_order_quantity"),
    "pack_qty": ("pack_size", "case_size", "case_pack", "units_per_pack", "units_per_case"),
    "unit_cost": ("cost_price", "purchase_price", "buying_price", "cost_per_unit"),
    "currency": ("currency_code",),
    "capacity_qty": ("capacity", "max_order_qty", "maximum_order_quantity", "supplier_capacity"),
    "date": ("sales_date", "sale_date", "transaction_date", "invoice_date", "business_date"),
    "quantity_sold": ("qty_sold", "units_sold", "sold_qty", "sales_qty", "sales_quantity", "sold_units"),
    "stockout_flag": ("stockout", "out_of_stock", "stock_out"),
    "promotion": ("promo", "on_promotion", "promotion_flag", "promo_flag"),
    "unit_price": ("selling_price", "sales_price", "retail_price", "price_per_unit"),
    "as_of": ("count_date", "stock_date", "snapshot_date", "inventory_date"),
    "on_hand": ("on_hand_qty", "qty_on_hand", "quantity_on_hand", "stock_on_hand", "soh"),
    "reserved": ("reserved_qty", "qty_reserved", "allocated", "allocated_qty"),
    "unusable": ("damaged", "blocked", "blocked_stock", "damaged_qty"),
    "po_number": ("po", "po_no", "purchase_order", "purchase_order_number", "purchase_order_no"),
    "line_number": ("line", "line_no", "po_line", "po_line_number"),
    "qty_open": ("open_qty", "open_quantity", "qty_outstanding", "outstanding_qty", "remaining_qty"),
    "expected_arrival": ("eta", "arrival_date", "expected_date", "expected_delivery", "expected_delivery_date", "delivery_date", "due_date"),
    "status": ("po_status", "order_status", "line_status"),
}


def detect_delimiter(text: str) -> str:
    """The separator that occurs most often outside quotes in the first line with content."""
    line = next((x for x in io.StringIO(text.removeprefix("\ufeff")) if x.strip()), "")
    plain = re.sub(r'"[^"]*"', "", line)
    return max(DELIMITERS, key=plain.count)  # the comma comes first and wins a tie


def _rows(text: str, delimiter: str) -> Iterator[list[str]]:
    try:
        yield from csv.reader(io.StringIO(text.removeprefix("\ufeff"), newline=""), delimiter=delimiter, strict=True)
    except csv.Error as error:
        raise ValueError(f"The file cannot be read as CSV: {error}.") from None


def headers(text: str, delimiter: str) -> list[str]:
    found = [cell.strip() for cell in next(_rows(text, delimiter), [])]
    if not text.removeprefix("\ufeff").strip():
        raise ValueError("The file is empty.")
    if not any(found):
        raise ValueError("The first line of the file is empty. It must hold the column names.")
    return found


def _normal(header: str) -> str:
    return re.sub(r"[\W_]+", "_", header.casefold()).strip("_")


def suggest(found: list[str], columns: list[str]) -> dict[str, str | None]:
    """For each expected column the header that has its name, or else a known synonym. Two candidates give no suggestion."""
    free = [h for h in found if _normal(h)]
    result: dict[str, str | None] = dict.fromkeys(columns)
    for names in ({c: (_normal(c),) for c in columns}, {c: SYNONYMS.get(c, ()) for c in columns}):
        for column in columns:
            matches = [h for h in free if _normal(h) in names[column]]
            if result[column] is None and len(matches) == 1:
                result[column] = matches[0]
                free.remove(matches[0])
    return result


def remap(text: str, delimiter: str, mapping: dict[str, str], max_rows: int) -> str:
    """The same rows with commas and only the mapped columns, under their expected names. No cell is changed.

    Stops one row after `max_rows`, which is enough for the check to refuse the file.
    """
    rows = _rows(text, delimiter)
    header = [cell.strip() for cell in next(rows, [])]
    for column, source in mapping.items():
        if header.count(source) != 1:
            raise ValueError(f'The column "{source}", chosen for {column}, must occur exactly once in the file.')
    if len(set(mapping.values())) != len(mapping):
        raise ValueError("One column of the file is chosen for two fields.")
    order = [header.index(source) for source in mapping.values()]
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(mapping)
    filled = 0
    for cells in rows:
        filled += any(cell.strip() for cell in cells)
        if filled > max_rows + 1:
            break
        if not cells:
            writer.writerow([])  # keeps the row numbers of the file
        elif len(cells) == len(header):
            writer.writerow([cells[i] for i in order])
        else:  # keep the row broken, so that the check reports it instead of reading cells from the wrong columns
            writer.writerow(cells if len(cells) != len(order) else [*cells, ""])
    return out.getvalue()
