from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from invoice_extractor.amounts import detect_currency, parse_amount
from invoice_extractor.dates import parse_date, strip_dates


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
        ("1 234,56", "1234.56"),
        ("1\u00a0234.56", "1234.56"),
        ("1\u202f234\u202f567,89 \u20ac", "1234567.89"),
        ("CHF 1'234.50", "1234.50"),
        ("1,23,456.00", "123456.00"),
        ("\u20b912,34,567", "1234567"),
        ("Rs. 500/-", "500"),
        ("0,125", "0.125"),
        ("75.00-", "-75.00"),
        ("75.00- EUR", "-75.00"),
        ("(75.00) EUR", "-75.00"),
        ("\u221275.00", "-75.00"),
    ],
)
def test_parse_amount(text: str, expected: str) -> None:
    assert parse_amount(text) == Decimal(expected)


@pytest.mark.parametrize("text", ["", "n/a", "EUR", "1,2,3", "1,2345.00", "10.000,00.5", "1 234,567.89"])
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
        ("Total Rs. 500", "INR"),
        ("Total C$5.00", "CAD"),
        ("Total US$5.00", "USD"),
        ("Total $5.00, all prices in CAD", "CAD"),
        ("CAD drawings \u00a35.00", "GBP"),
        ("PHP development 5.00 EUR", "EUR"),
        ("Total 5.00 PHP", "PHP"),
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
        ("01-Dec-2026", date(2026, 12, 1)),
        ("1/Dec/26", date(2026, 12, 1)),
        ("2026/12/01", date(2026, 12, 1)),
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


def test_strip_dates_leaves_amounts_alone() -> None:
    text = "Due 15/01/2027 or 2027-01-15 or 15 May 2027: 1.234,56 and 20.00 and 5 May 100.00"
    assert strip_dates(text).split() == "Due or or : 1.234,56 and 20.00 and 5 May 100.00".split()


@pytest.mark.parametrize(
    "text",
    ["Friday, 15 January 2027", "Fri 15/01/2027", "Fri. Jan 15, 2027", "15th of January 2027", "15 Jan 27",
     "15th January, 27", "Jan 15, 27", "Jan 15 '27", "15 Jan 27   Terms: 30 days"],
)  # fmt: skip
def test_dates_with_a_weekday_or_a_short_year(text: str) -> None:
    parsed = parse_date(text)
    assert parsed is not None
    assert (parsed.value, parsed.ambiguous) == (date(2027, 1, 15), False)


@pytest.mark.parametrize(
    "text", ["15 January 30 days", "15 Jan 27.50", "Jan 15, 12:30", "15 Jan   27", "Friday", "Sunny 1 May 2026"]
)
def test_a_number_after_a_day_and_month_is_not_always_a_year(text: str) -> None:
    assert parse_date(text) is None


def test_strip_dates_keeps_a_short_number_after_a_date() -> None:
    assert strip_dates("Total 5 May 20").split() == ["Total", "5", "May", "20"]
    assert strip_dates("Total due 15th of January 2027: 20").split() == ["Total", "due", ":", "20"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Item \u00a35\nItem \u00a36\nTotal \u00a311\nA fee of USD 15 is charged", "GBP"),
        ("Item \u20ac5\nTotal \u20ac5\nApprox. USD 6.00", "EUR"),
        ("Item A$5\nTotal A$5\nUSD 3 fee", "AUD"),
        # The code is the currency of the totals, or used more often, or the symbol can stand for it.
        ("Item \u00a35\nItem \u00a36\nTotal USD 14", "USD"),
        ("Price \u20ac5\nUSD 12\nUSD 13", "USD"),
        ("Item $5\nTotal $5 CAD", "CAD"),
        ("Los Angeles, CA $50", "USD"),
        ("Grade A $50", "USD"),
    ],
)
def test_detect_currency_with_a_code_and_symbols(text: str, expected: str) -> None:
    assert detect_currency(text) == expected
