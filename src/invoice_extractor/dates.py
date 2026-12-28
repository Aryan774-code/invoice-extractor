"""Parsing of the date formats commonly found on invoices."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

_MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7, "aug": 8,
    "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12,
}  # fmt: skip
_MONTH = "(" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + ")"
_ORDINAL = r"(?:st|nd|rd|th)?"

_ISO = re.compile(r"(\d{4})([-/])(\d{1,2})\2(\d{1,2})(?!\d)")
_NUMERIC = re.compile(r"(\d{1,2})([./-])(\d{1,2})\2(\d{4}|\d{2})\b")
_DAY_MONTH_YEAR = re.compile(rf"(\d{{1,2}}){_ORDINAL}\s+{_MONTH}\.?,?\s+(\d{{4}})\b", re.IGNORECASE)
_DAY_MONTH_YEAR_JOINED = re.compile(
    rf"(\d{{1,2}})([-/])({_MONTH[1:-1]})\2(\d{{4}}|\d{{2}})\b", re.IGNORECASE
)
_MONTH_DAY_YEAR = re.compile(rf"{_MONTH}\.?\s+(\d{{1,2}}){_ORDINAL},?\s+(\d{{4}})\b", re.IGNORECASE)


@dataclass(frozen=True)
class ParsedDate:
    """A parsed date and whether day/month order had to be assumed."""

    value: date
    ambiguous: bool = False


def _full_year(digits: str) -> int:
    return int(digits) + 2000 if len(digits) == 2 else int(digits)


def _build(year: int, month: int, day: int, ambiguous: bool = False) -> ParsedDate | None:
    try:
        return ParsedDate(date(year, month, day), ambiguous)
    except ValueError:
        return None


def parse_date(text: str, dayfirst: bool = False) -> ParsedDate | None:
    """Parse a date at the start of ``text`` (leading whitespace is ignored).

    Supported: ``2026-12-01``, ``2026/12/01``, ``1 December 2026``,
    ``01-Dec-2026``, ``Dec 1, 2026``, ``01.12.2026`` (always day first) and ``01/12/2026`` or ``01-12-2026``.
    For the last two the order is inferred when one number is above 12;
    otherwise ``dayfirst`` decides and the result is flagged ``ambiguous``.
    """
    text = text.lstrip()

    if match := _ISO.match(text):
        return _build(int(match[1]), int(match[3]), int(match[4]))

    if match := _DAY_MONTH_YEAR.match(text):
        return _build(int(match[3]), _MONTHS[match[2].lower()], int(match[1]))

    if match := _DAY_MONTH_YEAR_JOINED.match(text):
        return _build(_full_year(match[4]), _MONTHS[match[3].lower()], int(match[1]))

    if match := _MONTH_DAY_YEAR.match(text):
        return _build(int(match[3]), _MONTHS[match[1].lower()], int(match[2]))

    if match := _NUMERIC.match(text):
        first, separator, second = int(match[1]), match[2], int(match[3])
        year = _full_year(match[4])
        if separator == ".":
            return _build(year, second, first)
        if first > 12 >= second:
            return _build(year, second, first)
        if second > 12 >= first:
            return _build(year, first, second)
        ambiguous = first != second
        if dayfirst:
            return _build(year, second, first, ambiguous)
        return _build(year, first, second, ambiguous)

    return None


def strip_dates(text: str) -> str:
    """Blank out every date in ``text``, so its digits are not read as an amount."""
    for pattern in (_ISO, _DAY_MONTH_YEAR, _DAY_MONTH_YEAR_JOINED, _MONTH_DAY_YEAR, _NUMERIC):
        text = pattern.sub(" ", text)
    return text
