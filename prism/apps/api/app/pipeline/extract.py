"""Rule-based extraction: labels, positions and table headings. No language model is used.

Every value keeps the exact text it came from and where that text sits on the page.
A value that cannot be found or does not fit its field stays empty.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from decimal import Decimal
from itertools import product
from statistics import median

from app.domain.normalize import CURRENCIES, money_currency, normalize, parse_date, parse_money, parse_quantity
from app.domain.schemas import DocumentSchema, FieldDef
from app.pipeline.reader import PageText, Span

STANDS_OUT = 1.3  # how much more room each letter of a heading must take than any other text; about 14% larger type


@dataclass
class Found:
    key: str
    kind: str
    row: int | None = None
    raw: str | None = None
    value: str | None = None
    page: int | None = None
    box: list[float] | None = None
    method: str | None = None
    score: float | None = None


@dataclass
class Row:
    page: PageText
    spans: list[Span]
    y: float  # tilt-corrected position, only used for ordering and spacing

    @property
    def text(self) -> str:
        return " ".join(s.text for s in self.spans)


@dataclass
class Column:
    """One table heading and the line items it may stand for."""

    span: Span
    exact: set[str] = field(default_factory=set)  # the heading is one of the known names
    likely: set[str] = field(default_factory=set)  # the heading contains a typical word


@dataclass
class Table:
    columns: list[Column]
    page: PageText
    rows: list[dict[int, Span]] = field(default_factory=list)


def heading(text: str) -> str:
    """A column heading without what is in brackets and without a currency: "Rate (INR)" is "rate"."""
    words = re.sub(r"\([^)]*\)", " ", text).split()
    return squeeze(" ".join(w for w in words if w.strip(".").upper() not in {*CURRENCIES, "RS"}))


def tidy(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower().replace("’", "'")).strip(" :.-")


def squeeze(text: str) -> str:
    """OCR sometimes drops spaces ("InvoiceNo"), so labels are compared without them."""
    return re.sub(r"[\s.:]", "", text.lower().replace("’", "'"))


def group_rows(page: PageText) -> list[Row]:
    if not page.spans:
        return []
    slope = math.tan(math.radians(page.skew)) * page.width / page.height
    line_height = median(s.height for s in page.spans)
    rows: list[Row] = []
    for span in sorted(page.spans, key=lambda s: s.middle - slope * s.x0):
        y = span.middle - slope * (span.x0 + span.x1) / 2
        if rows and abs(rows[-1].y - y) < 0.55 * line_height:
            rows[-1].spans.append(span)
        else:
            rows.append(Row(page, [span], y))
    for row in rows:
        row.spans.sort(key=lambda s: s.x0)
    return rows


def classify(rows: list[Row], schemas: dict[str, DocumentSchema]) -> str | None:
    """Accept a type only when its title stands alone near the top of page one.

    An invoice often carries a small "Purchase Order" label, so the biggest title wins, but only
    when it is clearly bigger. Otherwise the type stays unknown and a person decides.
    """
    sizes: dict[str, float] = {}
    for row in rows:
        if row.page.index == 0 and row.y < 0.35:
            for span in row.spans:
                for schema in schemas.values():
                    if title_of(span.text) in {squeeze(t) for t in schema.titles}:
                        sizes[schema.key] = max(sizes.get(schema.key, 0), letter_size(span))
    ranked = sorted(sizes, key=sizes.get, reverse=True)
    if not ranked or (len(ranked) > 1 and sizes[ranked[0]] < 1.5 * sizes[ranked[1]]):
        return None
    return ranked[0]


def title_of(text: str) -> str:
    """The main part of a title: "Goods Receipt cum Inspection Report (Original)" is a goods receipt."""
    return squeeze(re.split(r"\bcum\b|&|/|\band\b", re.sub(r"\([^)]*\)", " ", text.lower()))[0])


def letter_size(span: Span) -> float:
    """The room one letter takes. OCR draws its boxes loosely, so height alone says little."""
    return span.height * (span.x1 - span.x0) / max(len(span.text), 1)


def split_date(text: str, order: str) -> tuple[str, str] | None:
    """ "TV/882 dt. 21-12-2026" is a number and a date."""
    words = text.split()
    for n in range(1, len(words)):
        if parse_date(" ".join(words[n:]), order):
            number = [w for w in words[:n] if w.lower().strip(".:,") not in ("dt", "date", "dated", "/", "&", "-", "|", "of", "")]
            return " ".join(number).rstrip(",/"), " ".join(words[n:])
    return None


def label_remainder(text: str, alias: str) -> str | None:
    """Text after the label, "" when the span is only the label, None when it is not this label."""
    text = re.sub(r"^\s*(?:add|less)\s*[:.]\s*", "", text, flags=re.IGNORECASE)  # "Add: CGST"
    pattern = r"[\s.]*".join(re.escape(c) for c in squeeze(alias))
    match = re.match(rf"^{pattern}(?P<end>[\s.:#\-]*)(?P<rest>.*)$", text.strip().replace("’", "'"), re.IGNORECASE)
    if match is None:
        spaced = r"[\s.]*".join(re.escape(part) for part in alias.split())
        match = re.match(rf"^{spaced}(?P<end>[\s.:#\-]*)(?P<rest>.*)$", text.strip(), re.IGNORECASE)
    if match is None or (match["rest"] and not match["end"] and match["rest"][0].isalpha()):
        return None
    return match["rest"].strip()


class Extractor:
    def __init__(self, pages: list[PageText], schema: DocumentSchema, date_order: str):
        self.schema = schema
        self.date_order = date_order
        self.rows = [row for page in pages for row in group_rows(page)]
        self.labels = [a for f in schema.fields for a in f.aliases]
        self.known = {squeeze(a) for a in [*self.labels, *schema.other_labels]}
        self.header_rows: set[int] = set()
        self.table_rows: set[int] = set()

    def run(self) -> list[Found]:
        lines = self.line_items()
        found = {f.key: self.header_field(f) for f in self.schema.fields}
        for definition in self.schema.fields:
            if found[definition.key].value is None and definition.fallback:
                fallback = getattr(self, f"from_{definition.fallback}")(definition, found)
                if fallback:
                    found[definition.key] = fallback
        return [*found.values(), *lines]

    # --- header fields -------------------------------------------------------------------

    def header_field(self, definition: FieldDef) -> Found:
        last_header = max(self.header_rows, default=-1)
        first_unreadable: Found | None = None
        for alias in sorted(definition.aliases, key=len, reverse=True):
            for i, row in enumerate(self.rows):
                if i in self.table_rows or (definition.after_table and i <= last_header):
                    continue
                for span in row.spans:
                    rest = label_remainder(span.text, alias)
                    if rest is None or self.longer_label(span.text, alias):
                        continue
                    for candidate, text, how in self.candidates(definition, i, row, span, rest):
                        result = self.make(definition, row.page, candidate, text, f'label "{alias}", {how}')
                        if result.value is not None:
                            return result
                        first_unreadable = first_unreadable or result
        return self.from_shared_label(definition) or first_unreadable or Found(definition.key, definition.kind)

    def from_shared_label(self, definition: FieldDef) -> Found | None:
        """One label for two values, "Invoice No. & Date", followed by "882 dt. 21-12-2026"."""
        if definition.kind not in ("reference", "date"):
            return None
        numbers = [f for f in self.schema.fields if f.kind == "reference"]
        if definition.kind == "date":  # the date that belongs to a number: invoice_number and invoice_date
            numbers = [f for f in numbers if f.key.split("_")[0][:5] == definition.key.split("_")[0][:5]]
        else:
            numbers = [definition]
        names = {squeeze(a) for f in numbers for a in f.aliases}
        for i, row in enumerate(self.rows):
            for span in row.spans:
                label = re.match(r"^(.+?)\s*(?:&|/|\band\b)\s*(?:date|dt|dated)\b[\s.:]*(.*)$", span.text, re.IGNORECASE)
                if i in self.table_rows or not label or squeeze(label[1]) not in names:
                    continue
                for candidate, text, how in self.candidates(definition, i, row, span, label[2]):
                    if both := split_date(text, self.date_order):
                        return self.make(definition, row.page, candidate, both[definition.kind == "date"], f'label "{label[1].lower()} and date", {how}')
        return None

    def longer_label(self, text: str, alias: str) -> bool:
        """True when a more specific label matches, e.g. "Total Tax" while looking for "Total"."""
        return any(len(other) > len(alias) and label_remainder(text, other) is not None for other in self.labels)

    def is_label(self, span: Span) -> bool:
        if ":" in span.text and squeeze(span.text.split(":")[0]).rstrip("#-") in self.known:
            return True  # "PO No.: 71" is a label with its own value
        return squeeze(span.text).rstrip("#-") in self.known or any(label_remainder(span.text, alias) == "" for alias in self.labels)

    def candidates(self, definition: FieldDef, i: int, row: Row, label: Span, rest: str):
        """Where a label's value may be: same phrase, then to the right, then underneath."""
        rate = re.fullmatch(r"[@(]?\s*\d+(\.\d+)?\s*%\s*\)?", rest)  # "CGST @ 9%": the rate is not the amount
        aside = re.fullmatch(r"\([^)]*\)[\s:.]*", rest)  # "Amount Payable (Rs.)": the value is somewhere else
        if rest and not rate and not aside:
            yield label, rest, "same phrase"
            return
        right = [s for s in row.spans if s.x0 >= label.x1 - 0.005]
        beside = (right[-1] if definition.after_table else right[0]) if right else None  # a total stands in the last column
        if beside and self.is_label(beside):
            beside = None
        below = self.underneath(i, row, label)
        if beside and below and definition.kind == "text" and not label.text.rstrip().endswith(":"):
            other = self.underneath(i, row, beside)
            if other and abs(below.x0 - label.x0) < 0.01 and abs(other.x0 - beside.x0) < 0.01:
                return  # a row of labels with values below, or two rows of pairs? Any text fits a name, so do not guess
        if beside:
            yield beside, beside.text, "value to the right"
        if below:
            yield below, below.text, "value underneath"

    def underneath(self, i: int, row: Row, label: Span) -> Span | None:
        for below in self.rows[i + 1:i + 4]:
            if below.page is not row.page or below.y - row.y > 4 * max(label.height, 0.008):
                return None
            under = [s for s in below.spans if s.x0 < label.x1 + 0.01 and s.x1 > label.x0 - 0.01]
            if under:
                return None if self.is_label(under[0]) else under[0]
        return None

    def make(self, definition: FieldDef, page: PageText, span: Span, text: str, method: str, row: int | None = None) -> Found:
        return Found(definition.key, definition.kind, row, text, normalize(definition.kind, text, self.date_order),
                     page.index, self.evidence_box(span, text), method, span.score)

    @staticmethod
    def evidence_box(span: Span, text: str) -> list[float]:
        """Native text: the box of just the value's words. OCR: the box of the phrase it was read from."""
        words = []
        for word in reversed(span.words):
            words.insert(0, word)
            if squeeze("".join(w.text for w in words)) == squeeze(text):
                break
        else:
            words = [span]
        box = [min(w.x0 for w in words), min(w.y0 for w in words), max(w.x1 for w in words), max(w.y1 for w in words)]
        return [round(v, 5) for v in box]

    def from_heading(self, definition: FieldDef, _: dict) -> Found | None:
        """Vendor name without a label: the largest text near the top that is not the document title.

        It must clearly stand out. When other text is about as large, the choice would be a guess, so it stays empty.
        """
        titles = {squeeze(t) for t in self.schema.titles}
        top = [s for r in self.rows if r.page.index == 0 and r.y < 0.2 for s in r.spans
               if title_of(s.text) not in titles and re.search(r"[A-Za-z]{3}", s.text) and not self.is_label(s)
               and normalize("currency", s.text, self.date_order) is None]
        if not top:
            return None
        size = {id(s): letter_size(s) for s in top}
        span = max(top, key=lambda s: size[id(s)])
        if any(size[id(s)] * STANDS_OUT > size[id(span)] and squeeze(s.text) != squeeze(span.text) for s in top):
            return None
        return self.make(definition, self.rows[0].page, span, span.text, "largest heading near the top")

    def from_money_prefix(self, definition: FieldDef, found: dict[str, Found]) -> Found | None:
        """Currency printed next to the total, e.g. "INR 1,180.00"."""
        total = found.get("grand_total") or found.get("order_total")
        code = money_currency(total.raw) if total and total.raw else None
        if code is None:
            return None
        return Found(definition.key, definition.kind, None, total.raw, code, total.page, total.box,
                     "printed next to the total", total.score)

    # --- line items ----------------------------------------------------------------------

    def table_header(self, row: Row) -> list[Column] | None:
        columns = []
        for span in row.spans:
            name = heading(span.text)
            parts = {squeeze(p) for p in span.text.split("/")}
            words = set(re.findall(r"[a-z]+", span.text.lower()))
            column = Column(span)
            for d in self.schema.line_columns:
                aliases = {squeeze(a) for a in d.aliases}
                if name in aliases or (d.key == "description" and parts & aliases):
                    column.exact.add(d.key)
                elif words & set(d.words):
                    column.likely.add(d.key)
            if column.exact:
                column.likely = set()
            columns.append(column)
        known = meanings(columns)
        return columns if len(known) >= 3 and "description" in known else None

    def two_line_header(self, i: int) -> list[Column] | None:
        """Headings that continue on the next line, "Taxable" above "Value"."""
        row, more = self.rows[i], self.rows[i + 1] if i + 1 < len(self.rows) else None
        if more is None or more.page is not row.page or re.search(r"\d", row.text + more.text) \
                or more.y - row.y > 1.7 * median(s.height for s in row.page.spans):
            return None
        spans = []
        rest = list(more.spans)
        for span in row.spans:
            under = [s for s in rest if s.x0 < span.x1 and s.x1 > span.x0]
            rest = [s for s in rest if s not in under]
            for s in under:
                span = joined(span, s)
            spans.append(span)
        return self.table_header(Row(row.page, sorted([*spans, *rest], key=lambda s: s.x0), row.y))

    def ends_table(self, row: Row) -> bool:
        totals = [a for f in self.schema.fields if f.after_table for a in f.aliases]
        return any(label_remainder(span.text, a) is not None for span in row.spans[:2] for a in totals)

    def line_items(self) -> list[Found]:
        """First collect the rows under each heading, then decide which column is which, then read the values."""
        kinds = {d.key: d.kind for d in self.schema.line_columns}
        tables: list[Table] = []
        table: Table | None = None
        last: tuple[int, dict[int, Span]] | None = None
        for i, row in enumerate(self.rows):
            if i in self.header_rows:
                continue
            header, longer = self.table_header(row), self.two_line_header(i)
            if longer and len(meanings(longer)) > len(meanings(header or [])):
                header = longer
                self.header_rows.add(i + 1)
            if header:
                table, last = Table(header, row.page), None
                tables.append(table)
                self.header_rows.add(i)
                continue
            if table is None or row.page is not table.page:
                continue
            if self.ends_table(row):
                table = None
                continue
            if any(re.search(p, tidy(row.text)) for p in self.schema.ignore_rows):
                continue
            cells = self.assign(row, table.columns)
            numeric = {n for n, c in enumerate(table.columns) if any(kinds[k] in ("money", "quantity") for k in c.exact | c.likely)}
            if len([n for n in cells if n in numeric and re.search(r"\d", cells[n].text)]) >= max(1, min(2, len(numeric))):
                self.table_rows.add(i)
                table.rows.append(cells)
                last = (i, cells)
            elif last and last[0] == i - 1 and self.continues(row, self.rows[i - 1], cells, table):
                self.table_rows.add(i)
                (n, more), = cells.items()
                last[1][n] = joined(last[1][n], more)
                last = (i, last[1])

        found: list[Found] = []
        number = -1
        for table in tables:
            columns = self.name_columns(table)
            for cells in table.rows:
                number += 1
                self.split_quantity(cells, columns)
                for definition in self.schema.line_columns:
                    n = columns.get(definition.key)
                    if n is None and not definition.required:
                        continue
                    if n is not None and n in cells:
                        found.append(self.make(definition, table.page, cells[n], cells[n].text, "table column", number))
                    else:
                        found.append(Found(definition.key, definition.kind, number))
                self.unit_from_quantity(found, number)
        return found

    @staticmethod
    def continues(row: Row, previous: Row, cells: dict[int, Span], table: Table) -> bool:
        """A long description that runs on: one piece of text, close below, under the description heading."""
        return (len(row.spans) == 1 and len(cells) == 1 and "description" in table.columns[next(iter(cells))].exact | table.columns[next(iter(cells))].likely
                and row.y - previous.y < 1.42 * median(s.height for s in row.page.spans))

    @staticmethod
    def assign(row: Row, columns: list[Column]) -> dict[int, Span]:
        """Give each phrase to the heading it overlaps most, or is nearest to."""
        cells: dict[int, Span] = {}
        for span in row.spans:
            def distance(n: int) -> float:
                head = columns[n].span
                return max(span.x0, head.x0) - min(span.x1, head.x1)
            n = min(range(len(columns)), key=distance)
            if distance(n) < 0.12 and n not in cells:
                cells[n] = span
        return cells

    def name_columns(self, table: Table) -> dict[str, int]:
        """Which column holds what.

        One clear heading decides. Quantity, price and total that are not clear by their headings are accepted
        only when quantity times price gives the total on every row, and only one choice of columns does that.
        """
        exact = {d.key: [n for n, c in enumerate(table.columns) if d.key in c.exact] for d in self.schema.line_columns}
        likely = {d.key: [n for n, c in enumerate(table.columns) if d.key in c.likely] for d in self.schema.line_columns}
        named = {}
        for d in self.schema.line_columns:  # in the order of the settings, and one column has one meaning
            options = [n for n in exact[d.key] or likely[d.key] if n not in named.values()]
            if len(options) == 1:
                named[d.key] = options[0]
        money = ("quantity", "unit_price", "line_total")
        if not all(any(d.key == key for d in self.schema.line_columns) for key in money):
            return named
        if all(len(exact[key] + likely[key]) == 1 for key in money):
            chosen = tuple(named.get(key, -1) for key in money)
            if all(len(exact[key]) == 1 for key in money) or any(self.multiplies([row], chosen) for row in table.rows):
                return named
            return {key: n for key, n in named.items() if key not in money or exact[key]}  # a likely heading that the sums do not support
        taken = {n for key, n in named.items() if key not in money}
        free = [n for n in range(len(table.columns)) if n not in taken]
        choices = [exact[key] + likely[key] or free for key in money]
        fits = [c for c in product(*choices) if len(set(c)) == 3 and not set(c) & taken and self.multiplies(table.rows, c)]
        if len(fits) == 1:
            return {key: n for key, n in named.items() if key not in money} | dict(zip(money, fits[0], strict=True))
        # Not proven. Keep a column only when no other heading competes for the same meaning.
        return {key: n for key, n in named.items() if key not in money or len(exact[key] + likely[key]) == 1 or exact[key] == [n]}

    @staticmethod
    def multiplies(rows: list[dict[int, Span]], choice: tuple[int, int, int]) -> bool:
        telling = False
        for cells in rows:
            if any(n not in cells for n in choice):
                return False
            quantity, price, total = parse_quantity(cells[choice[0]].text), parse_money(cells[choice[1]].text), parse_money(cells[choice[2]].text)
            if quantity is None or price is None or total is None or abs(quantity[0] * price - total) > Decimal("0.05"):
                return False
            telling = telling or (quantity[0] not in (0, 1) and price not in (0, 1))
        return telling

    @staticmethod
    def split_quantity(cells: dict[int, Span], columns: dict[str, int]) -> None:
        """OCR may read two narrow columns as one phrase, "16 PCS", and it then lands under one of the headings."""
        quantity, unit = columns.get("quantity"), columns.get("unit")
        if quantity is not None and unit is not None and quantity not in cells and unit in cells and (parse_quantity(cells[unit].text) or (0, None))[1]:
            cells[quantity] = cells.pop(unit)

    @staticmethod
    def unit_from_quantity(found: list[Found], number: int) -> None:
        cells = {f.key: f for f in found if f.row == number}
        quantity, unit = cells.get("quantity"), cells.get("unit")
        parsed = parse_quantity(quantity.raw) if quantity and quantity.raw else None
        if not parsed or not parsed[1] or (unit and unit.value is not None):
            return
        if unit:
            found.remove(unit)
        found.append(Found("unit", "text", number, quantity.raw, parsed[1], quantity.page, quantity.box, "printed next to the quantity", quantity.score))


def meanings(columns: list[Column]) -> set[str]:
    return set().union(*(c.exact | c.likely for c in columns))


def joined(first: Span, more: Span) -> Span:
    scores = [s.score for s in (first, more) if s.score is not None]
    return Span(f"{first.text} {more.text}", min(first.x0, more.x0), min(first.y0, more.y0), max(first.x1, more.x1), max(first.y1, more.y1),
                min(scores, default=None), [*first.words, *more.words])


def document_kind(pages: list[PageText], schemas: dict[str, DocumentSchema]) -> str | None:
    return classify([row for page in pages for row in group_rows(page)], schemas)


def extract(pages: list[PageText], schemas: dict[str, DocumentSchema], date_order: str, kind: str | None = None):
    """Returns (document type or None, fields). `kind` is set when a person said what the document is."""
    kind = kind or document_kind(pages, schemas)
    if kind is None:
        return kind, []
    return kind, Extractor(pages, schemas[kind], date_order).run()
