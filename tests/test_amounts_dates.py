from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from invoice_extractor.amounts import detect_currency, parse_amount
from invoice_extractor.dates import parse_date


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1,234.56", "1234.56"),
        ("1.234,56", "1234.56"),
        ("$1,015.99", "1015.99"),
        ("\u20ac 2.080,12", "2080.12"),
        ("21,50", "21.50"),
        ("2,5", "2.5"),
        ("1,234", "1234"),
        ("1,234,567", "1234567"),
        ("1.234.567", "1234567"),
        ("48.75", "48.75"),
        ("1.234", "1.234"),
        ("12", "12"),
        ("-\u00a3250.00", "-250.00"),
        ("\u00a3-250.00", "-250.00"),
        ("(75.00)", "-75.00"),
        ("1250.00 EUR", "1250.00"),
        ("USD 99", "99"),
        ("12 hrs", "12"),
    ],
)
def test_parse_amount(text: str, expected: str) -> None:
    assert parse_amount(text) == Decimal(expected)


@pytest.mark.parametrize("text", ["", "n/a", "EUR", "1,2,3"])
def test_parse_amount_rejects_non_numbers(text: str) -> None:
    assert parse_amount(text) is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Currency: eur\nTotal $5", "EUR"),
        ("Total 10.00 GBP, paid 10.00 GBP, fee 1 USD", "GBP"),
        ("Total \u00a35.00", "GBP"),
        ("Total $5.00 and $6.00, was \u20ac1", "USD"),
        ("Total \u20b9 500", "INR"),
        ("Total 500", None),
    ],
)
def test_detect_currency(text: str, expected: str | None) -> None:
    assert detect_currency(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2026-12-01", date(2026, 12, 1)),
        ("  2026-12-01   Due Date: 2027-01-15", date(2026, 12, 1)),
        ("5 December 2026", date(2026, 12, 5)),
        ("5th Dec 2026", date(2026, 12, 5)),
        ("December 5, 2026", date(2026, 12, 5)),
        ("Sept. 9 2026", date(2026, 9, 9)),
        ("03.12.2026", date(2026, 12, 3)),
        ("25/12/2026", date(2026, 12, 25)),
        ("12/25/2026", date(2026, 12, 25)),
        ("12-25-26", date(2026, 12, 25)),
        ("07/07/2026", date(2026, 7, 7)),
    ],
)
def test_unambiguous_dates(text: str, expected: date) -> None:
    parsed = parse_date(text)
    assert parsed is not None
    assert (parsed.value, parsed.ambiguous) == (expected, False)


def test_ambiguous_date_follows_dayfirst_flag() -> None:
    month_first = parse_date("03/04/2026")
    day_first = parse_date("03/04/2026", dayfirst=True)
    assert month_first is not None and day_first is not None
    assert (month_first.value, month_first.ambiguous) == (date(2026, 3, 4), True)
    assert (day_first.value, day_first.ambiguous) == (date(2026, 4, 3), True)


@pytest.mark.parametrize("text", ["", "soon", "2026-13-40", "31/02/2026", "see 2026-12-01", "2.080,12"])
def test_not_a_date(text: str) -> None:
    assert parse_date(text) is None
