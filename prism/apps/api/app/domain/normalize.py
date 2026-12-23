"""Turn printed text into typed values. Anything unclear returns None; nothing is guessed."""

import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

CURRENCIES = {"INR", "USD", "EUR", "GBP", "AED", "AUD", "SGD", "JPY"}
SYMBOLS = {"₹": "INR", "RS": "INR", "RS.": "INR", "€": "EUR", "£": "GBP"}  # "$" is ambiguous on purpose

_CURRENCY = r"(?:[A-Z]{3}|Rs\.?|RS\.?|₹|€|£|\$)"
# Western 1,234,567.89, Indian 12,34,567.89 or no grouping at all.
_NUMBER = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d{1,2}(?:,\d{2})*,\d{3}(?:\.\d+)?|\d+(?:\.\d+)?"
_MONEY = re.compile(rf"^(?P<cur>{_CURRENCY})?\s*(?P<neg>-|\()?\s*(?P<num>{_NUMBER})\)?\s*(?P<cur2>[A-Z]{{3}})?(?:/-)?$")
_QUANTITY = re.compile(rf"^(?P<num>-?(?:{_NUMBER}))\s*(?P<unit>[A-Za-z]{{1,8}}\.?)?$")
_DATE_FORMATS = ["%Y-%m-%d", "%d %b %Y", "%d %B %Y", "%d-%b-%Y", "%d/%b/%Y", "%d-%b-%y", "%b %d %Y", "%B %d %Y"]


def parse_money(text: str) -> Decimal | None:
    match = _MONEY.match(text.strip())
    if not match:
        return None
    if match["cur"] and match["cur"].isalpha() and len(match["cur"]) == 3 and match["cur"] not in CURRENCIES:
        return None
    value = Decimal(match["num"].replace(",", ""))
    return -value if match["neg"] else value


def money_currency(text: str) -> str | None:
    match = _MONEY.match(text.strip())
    if not match:
        return None
    return parse_currency(match["cur"] or match["cur2"] or "")


def parse_quantity(text: str) -> tuple[Decimal, str | None] | None:
    match = _QUANTITY.match(text.strip())
    if not match:
        return None
    try:
        return Decimal(match["num"].replace(",", "")), match["unit"]
    except InvalidOperation:
        return None


def parse_currency(text: str) -> str | None:
    token = text.strip().upper()
    return token if token in CURRENCIES else SYMBOLS.get(token)


def parse_date(text: str, order: str = "DMY") -> date | None:
    """`order` is the tenant's setting for all-number dates such as 05-12-2026."""
    clean = re.sub(r"\s+", " ", text.strip().replace(",", " "))
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(clean, fmt).date()
        except ValueError:
            continue
    match = re.match(r"^(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})$", clean)
    if not match:
        return None
    first, second, year = (int(g) for g in match.groups())
    day, month = (first, second) if order == "DMY" else (second, first)
    try:
        return date(year, month, day)
    except ValueError:
        return None


def normalize(kind: str, text: str, date_order: str = "DMY") -> str | None:
    """The stored form of a value, or None when the text does not fit the field."""
    text = text.strip()
    if not text:
        return None
    if kind == "money":
        value = parse_money(text)
        return None if value is None else f"{value:f}"
    if kind == "quantity":
        parsed = parse_quantity(text)
        return None if parsed is None else f"{parsed[0]:f}"
    if kind == "currency":
        return parse_currency(text)
    if kind == "date":
        found = parse_date(text, date_order)
        return found.isoformat() if found else None
    if kind == "reference":
        return text if re.search(r"\d", text) and len(text) <= 60 else None
    return text if len(text) <= 300 else None


def compact(text: str) -> str:
    """For comparing names and numbers: letters and digits only, in any script."""
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if unicodedata.category(c)[0] in "LMN")
