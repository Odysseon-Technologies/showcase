"""Compare an invoice with what was ordered and what arrived. Pure rules: no database, no guessing.

For every order line:
    left to bill = the smaller of (ordered) and (accepted on receipts), minus what is already billed

Only goods that were accepted count. An invoice line is tied to an order line by item code, by an
identical description when the invoice shows no code, or by a person. Similar is never enough.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from decimal import Decimal

from app.domain.normalize import compact
from app.domain.validation import Issue, Value, plain, show

ZERO = Decimal("0")


@dataclass(frozen=True)
class Item:
    line: int  # position on its document, from 0
    sku: str | None
    description: str
    quantity: Decimal | None  # ordered, accepted or billed, depending on the document
    unit: str | None
    price: Decimal | None = None
    billed_before: Decimal = ZERO  # orders only: billed and accepted before PRISM was used
    rejected: Decimal = ZERO  # receipts only


@dataclass(frozen=True)
class Order:
    vendor: str
    reference: str
    currency: str
    lines: tuple[Item, ...]


@dataclass(frozen=True)
class Receipt:
    vendor: str
    reference: str
    order_reference: str
    received_on: str
    lines: tuple[Item, ...]


@dataclass(frozen=True)
class Invoice:
    vendor: str | None
    order_reference: str | None
    currency: str | None
    lines: tuple[Item, ...]


@dataclass(frozen=True)
class Rules:
    """Agreed with the customer and stored in the workspace settings."""

    price_tolerance: Decimal = ZERO  # in money, per unit
    price_tolerance_percent: Decimal = ZERO
    units: dict[str, tuple[str, Decimal]] = field(default_factory=dict)  # "DOZEN": ("PCS", 12)

    @classmethod
    def from_settings(cls, settings: dict) -> "Rules":
        return cls(Decimal(settings.get("price_tolerance", "0")), Decimal(settings.get("price_tolerance_percent", "0")),
                   {compact(name): (compact(base), Decimal(size)) for name, (base, size) in settings.get("units", {}).items()})

    def allowed(self, price: Decimal) -> Decimal:
        """Both limits must hold, so the stricter one decides."""
        return min(self.price_tolerance, price * self.price_tolerance_percent / 100)

    def factor(self, unit: str | None, into: str | None) -> Decimal | None:
        """How many `into` are in one `unit`. None when they cannot be compared."""
        a, b = compact(unit or ""), compact(into or "")
        if a == b:
            return Decimal("1")
        (base_a, size_a), (base_b, size_b) = (self.units.get(u, (u, Decimal("1"))) for u in (a, b))
        return size_a / size_b if base_a and base_a == base_b else None


@dataclass
class Balance:
    """One order line and everything that has happened to it. All quantities are in the order's unit."""

    item: Item
    accepted: Decimal = ZERO
    rejected: Decimal = ZERO

    @property
    def billed_before(self) -> Decimal:
        return self.item.billed_before

    @property
    def left(self) -> Decimal:
        return max(min(self.item.quantity, self.accepted) - self.billed_before, ZERO)


@dataclass
class Compared:
    """One invoice line beside its order line."""

    row: int
    order_line: int | None = None
    how: str | None = None  # "item code", "same description", "chosen by a person"
    quantity: Decimal | None = None  # converted to the order's unit
    price: Decimal | None = None


@dataclass
class Match:
    issues: list[Issue]
    order: int | None = None  # position in the list of orders that was passed in
    lines: list[Compared] = field(default_factory=list)


def same_party(a: str | None, b: str | None) -> bool:
    return bool(compact(a or "")) and compact(a or "") == compact(b or "")


def find_line(item: Item, lines: Iterable[Item]) -> tuple[Item | None, str | None, bool]:
    """Returns (order line, how it was found, True when several fit equally well)."""
    code = compact(item.sku or "")
    if code:
        fits, how = [x for x in lines if compact(x.sku or "") == code], "item code"
    else:
        fits, how = [x for x in lines if compact(x.description) == compact(item.description)], "same description"
    return (fits[0], how, False) if len(fits) == 1 else (None, None, len(fits) > 1)


def balances(order: Order, receipts: Iterable[Receipt], rules: Rules) -> tuple[list[Balance], list[tuple[Receipt, Item]]]:
    """Add up every receipt for an order. Receipt lines that cannot be tied to it are returned, not hidden."""
    result = {item.line: Balance(item) for item in order.lines}
    uncounted = []
    for receipt in receipts:
        for item in receipt.lines:
            target, _, _ = find_line(item, order.lines)
            factor = rules.factor(item.unit, target.unit) if target else None
            if target is None or factor is None:
                uncounted.append((receipt, item))
                continue
            result[target.line].accepted += item.quantity * factor
            result[target.line].rejected += item.rejected * factor
    return list(result.values()), uncounted


def match(invoice: Invoice, orders: list[Order], receipts: list[Receipt], rules: Rules, *,
          chosen: dict[int, int] | None = None, waiting: dict[int, Decimal] | None = None) -> Match:
    """`orders` and `receipts`: everything that carries the invoice's order number, from any supplier.
    `chosen`: order lines picked by a person, by invoice line. `waiting`: quantities on other invoices
    that nobody has approved yet, by order line."""
    if not invoice.order_reference:
        return Match([Issue("ORDER_NUMBER_MISSING", "blocking", "The invoice does not say which order it belongs to.", ["po_reference"])])
    reference = invoice.order_reference
    if not orders:
        return Match([Issue("ORDER_NOT_FOUND", "blocking",
                            f"Order {reference} is not in PRISM, so the invoice cannot be compared with it.", ["po_reference"])])
    position = next((i for i, o in enumerate(orders) if same_party(o.vendor, invoice.vendor)), None)
    if position is None:
        return Match([Issue("WRONG_SUPPLIER", "blocking", f"Order {orders[0].reference} was placed with {orders[0].vendor}, "
                            f"but this invoice is from {invoice.vendor or 'an unknown supplier'}.", ["vendor_name"])])
    order = orders[position]
    if invoice.currency != order.currency:
        return Match([Issue("CURRENCY_DIFFERS", "blocking", f"Order {order.reference} is in {order.currency}, "
                            f"but the invoice is in {invoice.currency or 'an unknown currency'}.", ["currency"])], position)

    issues: list[Issue] = []
    receipts = [r for r in receipts if same_party(r.vendor, order.vendor)]
    balance_list, uncounted = balances(order, receipts, rules)
    by_line = {b.item.line: b for b in balance_list}
    compared: list[Compared] = []
    for item in invoice.lines:
        line = Compared(item.line)
        compared.append(line)
        picked = by_line.get((chosen or {}).get(item.line))
        target, how, several = (picked.item, "chosen by a person", False) if picked else find_line(item, order.lines)
        name = f"Line {item.line + 1}"
        if target is None:
            text = (f"{name}, {item.description}, fits more than one line of order {order.reference}." if several
                    else f"{name}, {item.description}, is not on order {order.reference}.")
            issues.append(Issue("SEVERAL_ORDER_LINES" if several else "NOT_ON_ORDER", "blocking", text, ["sku", "description"], item.line,
                                {"order": order.reference, "item": item.sku or "", "description": item.description,
                                 "quantity": str(item.quantity), "billed": str(item.price)}))
            continue
        line.order_line, line.how = target.line, how
        if item.quantity is None or item.price is None:
            continue  # already reported as an incomplete line
        factor = rules.factor(item.unit, target.unit)
        if factor is None and not (item.unit and target.unit):
            factor = Decimal("1")
            issues.append(Issue("UNIT_NOT_STATED", "warning", f"{name} was compared without a unit, because the "
                                f"{'order' if item.unit else 'invoice'} does not state one.", ["unit", "quantity"], item.line))
        if factor is None:
            issues.append(Issue("UNIT_DIFFERS", "blocking", f"{name} is billed in {item.unit} but was ordered in {target.unit}, "
                                "and no conversion is set up.", ["unit"], item.line))
            continue
        line.quantity, line.price = item.quantity * factor, item.price / factor
        difference = line.price - target.price
        if abs(difference) > rules.allowed(target.price):
            higher = difference > 0
            issues.append(Issue("PRICE_HIGHER" if higher else "PRICE_LOWER", "blocking" if higher else "warning",
                                f"{name} costs {show(line.price)} each, but the order says {show(target.price)}.",
                                ["unit_price"], item.line,
                                {"ordered": str(target.price), "billed": str(line.price), "difference": str(difference)}))

    for balance in balance_list:
        rows = [c for c in compared if c.order_line == balance.item.line and c.quantity is not None]
        if rows and receipts:
            issues += _quantity_issues(rows, balance, (waiting or {}).get(balance.item.line, ZERO))
    if not receipts:
        issues.append(Issue("NOT_RECEIVED", "blocking", f"No delivery has been recorded for order {order.reference} yet."))
    # A second invoice for a whole order would repeat the same warning on every line, so say it once.
    shared = [i for i in issues if i.code == "OTHER_INVOICES_WAITING"]
    if len(shared) > 1:
        issues = [i for i in issues if i.code != "OTHER_INVOICES_WAITING"]
        issues.append(Issue("OTHER_INVOICES_WAITING", "warning", f"Other invoices waiting for approval bill the same items on {len(shared)} "
                            "lines. Together that is more than what is left to bill."))
    for receipt, item in uncounted:
        issues.append(Issue("RECEIPT_LINE_NOT_COUNTED", "warning", f"{item.description} on receipt {receipt.reference} "
                            f"could not be tied to order {order.reference}, so it was not counted."))
    issues.sort(key=lambda i: (i.row is None, i.row or 0))
    return Match(issues, position, compared)


def _quantity_issues(rows: list[Compared], balance: Balance, waiting: Decimal) -> list[Issue]:
    item, billed = balance.item, sum((c.quantity for c in rows), ZERO)
    row = rows[-1].row
    name = f"Line {row + 1}" if len(rows) == 1 else "Lines " + " and ".join(str(c.row + 1) for c in rows)
    unit = f" {item.unit}" if item.unit else ""
    details = {"ordered": str(item.quantity), "accepted": str(balance.accepted), "billed_before": str(balance.billed_before),
               "billed_now": str(billed), "left": str(balance.left)}
    if balance.accepted == 0:
        return [Issue("NOT_RECEIVED", "blocking", f"{name}: no accepted delivery of {item.description} has been recorded.",
                      ["quantity"], row, details)]
    if billed > balance.left:
        ordered_less = item.quantity < balance.accepted
        limit = f"{plain(item.quantity)} were ordered" if ordered_less else f"{plain(balance.accepted)} were accepted"
        before = f" and {plain(balance.billed_before)} are already billed" if balance.billed_before else ""
        return [Issue("MORE_THAN_ORDERED" if ordered_less else "MORE_THAN_RECEIVED", "blocking",
                      f"{name} bills {plain(billed)}{unit}, but only {plain(balance.left)} can be billed. {limit}{before}.",
                      ["quantity"], row, {**details, "too_many": str(billed - balance.left)})]
    if waiting and billed + waiting > balance.left:
        return [Issue("OTHER_INVOICES_WAITING", "warning", f"{name}: other invoices waiting for approval bill {plain(waiting)}{unit} "
                      f"of the same item. Together that is more than the {plain(balance.left)} left.", ["quantity"], row, details)]
    return []


# --- from extracted values to the shapes above --------------------------------------------------

def _tables(values: list[Value]) -> tuple[dict[str, str | None], list[tuple[int, dict[str, str | None]]]]:
    rows: dict[int, dict[str, str | None]] = {}
    for v in values:
        if v.row is not None:
            rows.setdefault(v.row, {})[v.key] = v.value
    return {v.key: v.value for v in values if v.row is None}, sorted(rows.items())


def _number(text: str | None) -> Decimal | None:
    return None if text is None else Decimal(text)


def _item(row: int, cells: dict[str, str | None], quantity: str) -> Item:
    return Item(row, cells.get("sku"), cells.get("description") or "", _number(cells.get(quantity)), cells.get("unit"),
                _number(cells.get("unit_price")), ZERO, _number(cells.get("rejected")) or ZERO)


def invoice_from(values: list[Value]) -> Invoice:
    head, rows = _tables(values)
    return Invoice(head.get("vendor_name"), head.get("po_reference"), head.get("currency"),
                   tuple(_item(i, cells, "quantity") for i, cells in rows))


def order_from(values: list[Value]) -> Order:
    head, rows = _tables(values)
    return Order(head["vendor_name"], head["po_number"], head["currency"], tuple(_item(i, cells, "quantity") for i, cells in rows))


def receipt_from(values: list[Value]) -> Receipt:
    head, rows = _tables(values)
    return Receipt(head["vendor_name"], head["receipt_number"], head["po_reference"], head["received_date"],
                   tuple(replace(_item(i, cells, "accepted"), price=None) for i, cells in rows))
