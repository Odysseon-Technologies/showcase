"""Business checks. Plain arithmetic with Decimal: no AI and no floating point."""

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from app.domain.schemas import DocumentSchema

CENT = Decimal("0.01")
TAX_PARTS = ("tax_cgst", "tax_sgst", "tax_igst")
LOW_SCORE = 0.80
MOST_ROUNDING = Decimal("10")  # some invoices round to the nearest ten
NUMBERS = ("quantity", "unit_price", "line_total", "discount", "received", "accepted", "rejected", "dispatched", "delivered")


@dataclass
class Value:
    """The current value of one field, after any human correction."""

    key: str
    value: str | None
    row: int | None = None
    engine_score: float | None = None  # only for text read by OCR
    human_checked: bool = False


@dataclass
class Issue:
    code: str
    severity: str  # "blocking" stops the document; "warning" informs the reviewer
    message: str
    field_keys: list[str] = field(default_factory=list)
    row: int | None = None
    details: dict = field(default_factory=dict)


def rounded(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def show(value: Decimal) -> str:
    return f"{value:,.2f}"


def plain(value: Decimal) -> str:
    """A quantity without padding: 60, not 60.000."""
    text = f"{value:f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def check(schema: DocumentSchema, values: list[Value], *, tolerance: Decimal, line_tolerance: Decimal) -> list[Issue]:
    issues: list[Issue] = []
    header = {v.key: v for v in values if v.row is None}
    rows: dict[int, dict[str, Value]] = {}
    for v in values:
        if v.row is not None:
            rows.setdefault(v.row, {})[v.key] = v

    def amount(key: str) -> Decimal | None:
        v = header.get(key)
        return Decimal(v.value) if v and v.value is not None else None

    for definition in schema.fields:
        v = header.get(definition.key)
        if definition.required and (v is None or v.value is None):
            issues.append(Issue("REQUIRED_FIELD_MISSING", "blocking",
                                f"{definition.label} was not found on the document.", [definition.key]))

    for v in values:
        if v.engine_score is not None and v.value is not None and v.engine_score < LOW_SCORE and not v.human_checked:
            label = schema.definition(v.key, v.row is not None).label
            where = f" on line {v.row + 1}" if v.row is not None else ""
            issues.append(Issue("LOW_OCR_SCORE", "blocking",
                                f"{label}{where} was hard to read. Compare it with the page and confirm or correct it.",
                                [v.key], v.row, {"engine_score": round(v.engine_score, 3)}))

    if not rows:
        issues.append(Issue("NO_LINE_ITEMS", "blocking", "No line items were found."))
    grand_total = amount("grand_total")
    if grand_total is not None and grand_total < 0:
        issues.append(Issue("NEGATIVE_TOTAL", "blocking", "The total is negative. Credit notes are not supported yet.", ["grand_total"]))

    line_sum: Decimal | None = Decimal("0")
    for row, cells in sorted(rows.items()):
        missing = [d for d in schema.line_columns
                   if d.required and (d.key not in cells or cells[d.key].value is None)]
        if missing:
            line_sum = None
            names = ", ".join(d.label.lower() for d in missing)
            issues.append(Issue("LINE_INCOMPLETE", "blocking", f"Line {row + 1} is missing: {names}.",
                                [d.key for d in missing], row))
            continue
        number = {k: Decimal(v.value) for k, v in cells.items() if k in NUMBERS and v.value is not None}
        if any(number.get(k, 0) < 0 for k in ("quantity", "accepted", "delivered")):
            issues.append(Issue("NEGATIVE_QUANTITY", "blocking",
                                f"Line {row + 1} has a negative quantity. Returns and credit notes are not supported yet.",
                                ["quantity", "accepted", "delivered"], row))
        if "received" in number and number["received"] != number["accepted"] + number.get("rejected", 0):
            issues.append(Issue("RECEIPT_COUNT_MISMATCH", "blocking",
                                f"Line {row + 1}: accepted and rejected do not add up to the {plain(number['received'])} received.",
                                ["accepted", "rejected", "received"], row))
        if "dispatched" in number and number["dispatched"] != number["delivered"]:
            sent, arrived = plain(number["dispatched"]), plain(number["delivered"])
            issues.append(Issue("DELIVERY_DIFFERENCE", "blocking", f"Line {row + 1}: {sent} were sent, but {arrived} arrived in good order.",
                                ["delivered", "dispatched"], row, {"sent": sent, "arrived": arrived}))
        if not {"quantity", "unit_price", "line_total"} <= number.keys():
            line_sum = None
            continue
        quantity, price, total = number["quantity"], number["unit_price"], number["line_total"]
        discount = Decimal(cells["discount"].value) if "discount" in cells and cells["discount"].value else Decimal("0")
        expected = rounded(quantity * price - discount)
        if line_sum is not None:
            line_sum += total
        if abs(expected - total) > line_tolerance:
            issues.append(Issue("LINE_TOTAL_MISMATCH", "blocking",
                                f"Line {row + 1}: quantity times price is {show(expected)}, but the page says {show(total)}.",
                                ["quantity", "unit_price", "line_total"], row,
                                {"expected": str(expected), "stated": str(total), "difference": str(total - expected),
                                 "tolerance": str(line_tolerance)}))

    subtotal = amount("subtotal")
    if rows and line_sum is not None and subtotal is not None and abs(line_sum - subtotal) > tolerance:
        issues.append(Issue("SUBTOTAL_MISMATCH", "blocking",
                            f"The line items add up to {show(line_sum)}, but the subtotal says {show(subtotal)}.",
                            ["subtotal"], None,
                            {"expected": str(line_sum), "stated": str(subtotal), "difference": str(subtotal - line_sum),
                             "tolerance": str(tolerance)}))

    parts = [amount(k) for k in TAX_PARTS if amount(k) is not None]
    tax = amount("tax_total")
    if tax is None and parts:
        tax = sum(parts, Decimal("0"))
    elif tax is not None and parts and abs(tax - sum(parts, Decimal("0"))) > tolerance:
        issues.append(Issue("TAX_PARTS_MISMATCH", "blocking", "The separate tax amounts do not add up to the tax total.",
                            ["tax_total"]))
    if tax is None and any(d.key == "tax_total" for d in schema.fields):
        issues.append(Issue("TAX_NOT_STATED", "warning", "No tax amount was found, so it was counted as zero.", ["tax_total"]))

    base = subtotal if subtotal is not None else (line_sum if rows else None)
    if grand_total is not None and base is not None:
        rounding = amount("rounding") or Decimal("0")
        if abs(rounding) > MOST_ROUNDING:
            rounding = Decimal("0")  # not a rounding any more, so the difference is reported
        expected = rounded(base - (amount("discount_total") or 0) + (tax or 0) + (amount("shipping_total") or 0) + rounding)
        difference = grand_total - expected
        if abs(difference) > tolerance:
            issues.append(Issue("TOTAL_MISMATCH", "blocking",
                                f"The amounts add up to {show(expected)}, but the grand total says {show(grand_total)}. "
                                f"The difference is {show(abs(difference))}.",
                                ["grand_total"], None,
                                {"expected": str(expected), "stated": str(grand_total), "difference": str(difference),
                                 "tolerance": str(tolerance)}))
    return issues
