"""Parsing of money amounts and currency detection."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

CURRENCY_SYMBOLS = {"$": "USD", "\u20ac": "EUR", "\u00a3": "GBP", "\u20b9": "INR", "\u00a5": "JPY"}
CURRENCY_CODES = ("USD", "EUR", "GBP", "INR", "CAD", "AUD", "CHF", "JPY", "SGD", "AED", "NZD", "SEK")

_SYMBOL_CLASS = "[" + re.escape("".join(CURRENCY_SYMBOLS)) + "]"
_CODE_GROUP = "(?:" + "|".join(CURRENCY_CODES) + ")"

#: Regex source for one money token such as ``$1,234.50``, ``-£250.00`` or ``1.234,50 EUR``.
MONEY_PATTERN = (
    rf"-?(?:{_CODE_GROUP}\s?|{_SYMBOL_CLASS}\s?)?-?\d[\d.,]*(?:\s?{_CODE_GROUP}\b)?"
)

#: A bare number inside a longer line (no trailing separator).
NUMBER_TOKEN = re.compile(r"\d[\d.,]*\d|\d")

_EXPLICIT_CURRENCY = re.compile(rf"\bcurrency\s*[:\-]?\s*({_CODE_GROUP})\b", re.IGNORECASE)
_CODE = re.compile(rf"\b({_CODE_GROUP})\b")
_GROUPED = re.compile(r"\d{1,3}([.,]\d{3})+")


def parse_amount(text: str) -> Decimal | None:
    """Parse a money or quantity string into a :class:`~decimal.Decimal`.

    Both ``1,234.56`` and ``1.234,56`` are understood. When only one kind of
    separator is present:

    * ``,`` followed by exactly three digits is a thousands separator
      (``1,234`` -> 1234), otherwise a decimal comma (``21,50`` -> 21.50);
    * ``.`` is a decimal point unless it appears more than once
      (``1.234.567`` -> 1234567).

    Returns ``None`` when ``text`` holds no number.
    """
    cleaned = text.strip()
    negative = cleaned.startswith("(") and cleaned.endswith(")")
    match = NUMBER_TOKEN.search(cleaned)
    if match is None:
        return None
    if "-" in cleaned[: match.start()]:
        negative = True
    digits = match.group(0)

    has_comma, has_dot = "," in digits, "." in digits
    if has_comma and has_dot:
        if digits.rfind(",") > digits.rfind("."):
            digits = digits.replace(".", "").replace(",", ".")
        else:
            digits = digits.replace(",", "")
    elif has_comma:
        if _GROUPED.fullmatch(digits):
            digits = digits.replace(",", "")
        elif digits.count(",") == 1:
            digits = digits.replace(",", ".")
        else:
            return None
    elif has_dot and digits.count(".") > 1:
        if not _GROUPED.fullmatch(digits):
            return None
        digits = digits.replace(".", "")

    try:
        value = Decimal(digits)
    except InvalidOperation:
        return None
    return -value if negative else value


def detect_currency(text: str) -> str | None:
    """Return an ISO currency code for the document, or ``None``.

    Order of preference: an explicit ``Currency: XXX`` line, the most frequent
    ISO code in the text, then the most frequent currency symbol. A bare ``$``
    is reported as USD, which is an assumption (it could be CAD, AUD, ...).
    """
    explicit = _EXPLICIT_CURRENCY.search(text)
    if explicit:
        return explicit.group(1).upper()

    codes = _CODE.findall(text)
    if codes:
        return max(CURRENCY_CODES, key=lambda code: (codes.count(code), -CURRENCY_CODES.index(code)))

    counts = {symbol: text.count(symbol) for symbol in CURRENCY_SYMBOLS}
    symbol = max(counts, key=lambda s: counts[s])
    return CURRENCY_SYMBOLS[symbol] if counts[symbol] else None
