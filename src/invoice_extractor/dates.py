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
_DAY_MONTH = rf"(\d{{1,2}}){_ORDINAL}\s+(?:of\s+)?{_MONTH}\.?,?"
_MONTH_DAY = rf"{_MONTH}\.?\s+(\d{{1,2}}){_ORDINAL},?"
_DAY_MONTH_YEAR = re.compile(rf"{_DAY_MONTH}\s+(\d{{4}})\b", re.IGNORECASE)
_DAY_MONTH_YEAR_JOINED = re.compile(
    rf"(\d{{1,2}})([-/])({_MONTH[1:-1]})\2(\d{{4}}|\d{{2}})\b", re.IGNORECASE
)
_MONTH_DAY_YEAR = re.compile(rf"{_MONTH_DAY}\s+(\d{{4}})\b", re.IGNORECASE)
#: "15 Jan 27" and "Jan 15, 27". Only read where a date is expected: elsewhere
#: "5 May 20" may be a date and an amount. "15 Jan 27.50" and "15 Jan 30 days" are not dates.
_SHORT_YEAR = r"\s['\u2019]?(\d{2})\b(?![.,:]\d|\s*days?\b)"
_DAY_MONTH_SHORT_YEAR = re.compile(_DAY_MONTH + _SHORT_YEAR, re.IGNORECASE)
_MONTH_DAY_SHORT_YEAR = re.compile(_MONTH_DAY + _SHORT_YEAR, re.IGNORECASE)
_WEEKDAY = re.compile(
    r"(?:mon|tue|wednes|thurs|fri|satur|sun)day\b[.,]?\s*|(?:mon|tues?|wed|thur?s?|fri|sat|sun)\b[.,]?\s*", re.IGNORECASE
)
_MONTH_NAME = re.compile(rf"\b{_MONTH}\b", re.IGNORECASE)
_PERIOD_WORDS = re.compile(rf"\b(?:{_MONTH}|to|until|of)\b|\d(?:st|nd|rd|th)\b", re.IGNORECASE)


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
    A weekday may stand in front. The year may have two digits, except in the first two forms.
    """
    text = text.lstrip()
    if weekday := _WEEKDAY.match(text):
        text = text[weekday.end() :]

    if match := _ISO.match(text):
        return _build(int(match[1]), int(match[3]), int(match[4]))

    if match := _DAY_MONTH_YEAR.match(text) or _DAY_MONTH_SHORT_YEAR.match(text):
        return _build(_full_year(match[3]), _MONTHS[match[2].lower()], int(match[1]))

    if match := _DAY_MONTH_YEAR_JOINED.match(text):
        return _build(_full_year(match[4]), _MONTHS[match[3].lower()], int(match[1]))

    if match := _MONTH_DAY_YEAR.match(text) or _MONTH_DAY_SHORT_YEAR.match(text):
        return _build(_full_year(match[3]), _MONTHS[match[1].lower()], int(match[2]))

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


def is_period(text: str) -> bool:
    """Whether ``text`` is a date, or only names of months with numbers ("1 November to 30 November")."""
    if parse_date(text) is not None:
        return True
    return bool(_MONTH_NAME.search(text)) and not re.search(r"[^\W\d_]", _PERIOD_WORDS.sub("", text))


def strip_dates(text: str) -> str:
    """Blank out every date in ``text``, so its digits are not read as an amount."""
    for pattern in (_ISO, _DAY_MONTH_YEAR, _DAY_MONTH_YEAR_JOINED, _MONTH_DAY_YEAR, _NUMERIC):
        text = pattern.sub(" ", text)
    return text
