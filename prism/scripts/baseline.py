"""A deliberately simple reader, to show what PRISM adds: search patterns on the text inside the PDF, and no OCR.

It is the kind of script somebody writes in an afternoon. It knows the usual words, but not where anything is on the page.
"""

import re
from pathlib import Path

import pypdfium2

from app.domain.normalize import normalize

TITLES = [("purchase order", "purchase_order"), ("goods rece", "goods_receipt"), ("delivery note", "delivery_note"), ("proof of delivery", "delivery_note"),
          ("invoice", "invoice")]
REFERENCE = r"[ \t]*(?:number|no\.?|#|ref\.?)?[ \t]*[:.]?\s+([A-Z0-9][A-Z0-9/-]*\d[A-Z0-9/-]*)"
DATE = r"[ \t]*[:.]?\s+(\d[\w .,/-]{5,16}\d{2,4})"
MONEY = r"[^\d\n]*\s+(?:[A-Z]{3}|Rs\.?|£|\$)?[ \t]*([\d,]+\.\d\d)"
PATTERNS = {
    "invoice": {"invoice_number": ("reference", "(?:invoice|bill)" + REFERENCE), "invoice_date": ("date", "(?:invoice |bill )?date" + DATE),
                "po_reference": ("reference", r"(?:purchase order|p\.?o\.?|order)" + REFERENCE), "subtotal": ("money", "sub-?[ ]?total" + MONEY),
                "tax_cgst": ("money", "cgst(?:[ @]*\\d+%)?" + MONEY), "tax_sgst": ("money", "sgst(?:[ @]*\\d+%)?" + MONEY),
                "grand_total": ("money", "(?:grand total|total amount|amount due|total payable)" + MONEY)},
    "purchase_order": {"po_number": ("reference", r"(?:purchase order|p\.?o\.?|order)" + REFERENCE), "po_date": ("date", "(?:order |po )?date" + DATE),
                       "order_total": ("money", "(?:order total|grand total|total)" + MONEY)},
    "goods_receipt": {"receipt_number": ("reference", "(?:grn|receipt)" + REFERENCE), "received_date": ("date", "(?:received |grn )?date" + DATE),
                      "po_reference": ("reference", r"(?:purchase order|p\.?o\.?|order)" + REFERENCE)},
    "delivery_note": {"delivery_number": ("reference", "delivery note" + REFERENCE), "shipment_reference": ("reference", "shipment" + REFERENCE),
                      "delivery_date": ("date", "(?:delivery )?date" + DATE)},
}
LINE = re.compile(r"^(?:\d+\s+)?(.+?)\s+([\d.]+)\s+(?:[A-Z]+\s+)?([\d,]+\.\d\d)\s+([\d,]+\.\d\d)\s*$", re.M)


def read_simply(path: Path) -> tuple[str | None, dict]:
    """Returns the type and {(line or None, name): value}."""
    if path.suffix != ".pdf":
        return None, {}
    text = "\n".join(page.get_textpage().get_text_range().replace("\r", "") for page in pypdfium2.PdfDocument(path))
    kind = next((k for title, k in TITLES if title in text.lower()), None)
    if kind is None:
        return None, {}
    values = {}
    for key, (what, pattern) in PATTERNS[kind].items():
        if found := re.search(pattern, text, re.I):
            values[None, key] = value_of(what, found[1])
    if kind in ("invoice", "purchase_order"):
        for n, m in enumerate(LINE.finditer(text)):
            values |= {(n, "description"): value_of("text", m[1]), (n, "quantity"): value_of("quantity", m[2]),
                       (n, "unit_price"): value_of("money", m[3]), (n, "line_total"): value_of("money", m[4])}
    return kind, {slot: v for slot, v in values.items() if v is not None}


def value_of(kind: str, text: str) -> str | None:
    return normalize(kind, text, "DMY")
