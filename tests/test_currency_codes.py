"""The currency where the code stands apart from its amount, and words that only look like a code."""

from __future__ import annotations

import pytest

from invoice_extractor import extract_invoice

from .conftest import TODAY

HEADER = "Acme Ltd\nInvoice No: 88231\nDate: 2026-12-03\n\nDescription        Qty   Unit Price   Amount\n"


def currency(lines: str) -> str | None:
    return extract_invoice(f"{HEADER}{lines}\n", today=TODAY).currency


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("Total CAD: $1,000.00", "CAD"),
        ("Total SGD    $1,000.00", "SGD"),
        ("Total Due CAD   $1,000.00", "CAD"),
        ("Total amount due NZD: $1,000.00", "NZD"),
        ("Total CAD    -$1,000.00", "CAD"),
        ("Total ($CAD) $1,000.00", "CAD"),
        ("Total AU$1,000.00", "AUD"),
        ("Subtotal $1,000.00\nTotal A$1,000.00", "AUD"),
        ("Total CDN $1,000.00", "CAD"),
        ("Total CDN$ 1,000.00", "CAD"),
        ("Total   CDN   $1,000.00", "CAD"),
        ("Total    $1,000.00 CDN", "CAD"),
        ("Total: $1,000.00 (CDN)", "CAD"),
    ],
)
def test_the_total_says_which_dollars_the_rows_are_in(line: str, expected: str) -> None:
    assert currency(f"Bolt               1     $1,000.00     $1,000.00\n{line}") == expected


@pytest.mark.parametrize(
    ("lines", "expected"),
    [
        ("Hosting, 5 CDN nodes   1   $100.00   $100.00\nTotal $100.00", "USD"),
        ("Charges CDN 12 nodes               $100.00\nTotal $100.00", "USD"),
        ("CDN traffic            1   \u00a3100.00   \u00a3100.00\nTotal \u00a3100.00", "GBP"),
        ("Design fee CAD             $100.00\nTotal $100.00", "USD"),
        ("Drawing 5 (CAD)        1   $100.00   $100.00\nTotal $100.00", "USD"),
        ("Widget                 1   $100.00   $100.00\nTotal $100.00\nTotal AU$150.00", "USD"),
        ("Widget                 1   $100.00   $100.00\nTotal US$100.00", "USD"),
    ],
)
def test_goods_and_conversions_do_not_change_the_currency(lines: str, expected: str) -> None:
    assert currency(lines) == expected
