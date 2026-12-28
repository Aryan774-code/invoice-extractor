"""Number formats and signs inside whole invoices."""

from __future__ import annotations

from decimal import Decimal

import pytest

from .helpers import extract, rows


@pytest.mark.parametrize("space", [" ", "\u00a0", "\u202f"])
@pytest.mark.parametrize("gap", ["   ", " "])
def test_space_as_thousands_separator(space: str, gap: str) -> None:
    table = [
        ["Description", "Qty", "Unit Price", "Amount"],
        ["Server", "1", "1 234,56", "1 234,56"],
        ["Cable", "2", "1 000,00", "2 000,00"],
    ]
    body = "\n".join(gap.join(cell.replace(" ", space) if cell[0].isdigit() else cell for cell in row) for row in table)
    invoice = extract(f"{body}\nSubtotal 3{space}234,56\nVAT 20% 646,91\nTotal 3{space}881,47 \u20ac\n")
    assert rows(invoice) == [("Server", "1", "1234.56", "1234.56"), ("Cable", "2", "1000.00", "2000.00")]
    assert (invoice.subtotal, invoice.total) == (Decimal("3234.56"), Decimal("3881.47"))
    assert (invoice.currency, invoice.warnings) == ("EUR", [])


def test_indian_grouping_and_rupees() -> None:
    invoice = extract(
        "Description   Qty   Rate          Amount\n"
        "Office chair   2    \u20b961,728.00   \u20b91,23,456.00\n"
        "Total   \u20b91,23,456.00\n"
    )
    assert rows(invoice) == [("Office chair", "2", "61728.00", "123456.00")]
    assert (invoice.total, invoice.currency, invoice.warnings) == (Decimal("123456.00"), "INR", [])


def test_quantity_next_to_a_number_is_not_joined_when_the_row_adds_up() -> None:
    invoice = extract("Description Qty Unit Price Amount\nBolt M8 1 100 5.00 500.00\nTotal 500.00 USD\n")
    assert rows(invoice) == [("Bolt M8 1", "100", "5.00", "500.00")]
    assert invoice.warnings == []


def test_undecidable_space_is_reported() -> None:
    invoice = extract("Description Amount\nPhase 2 500.00\nTotal 500.00 USD\n")
    assert rows(invoice) == [("Phase 2", None, None, "500.00")]
    assert invoice.warnings == [
        "item row 'Phase 2 500.00' is ambiguous: a space may separate columns or thousands; amount read as 500.00"
    ]


def test_dot_with_three_decimals_keeps_its_meaning_and_warns() -> None:
    invoice = extract("Subtotal 1.234\nTotal 1.234 EUR\n")
    assert invoice.total == Decimal("1.234")
    assert "total '1.234' is ambiguous; read as 1.234 (decimal point), not 1234" in invoice.warnings


def test_three_decimal_unit_price_confirmed_by_the_row_is_not_ambiguous() -> None:
    invoice = extract("Description  Qty  Unit Price  Amount\nFuel         100  1.234       123.40\nTotal 123.40 EUR\n")
    assert invoice.line_items[0].unit_price == Decimal("1.234")
    assert invoice.warnings == []


def test_comma_group_is_only_doubtful_next_to_decimal_commas() -> None:
    european = extract("Subtotal 21,50\nShipping 1,234\nTotal 1.255,50 EUR\n")
    assert european.shipping == Decimal("1234")
    assert "shipping '1,234' is ambiguous; read as 1234 (thousands separator), not 1.234" in european.warnings
    assert extract("Total $1,234\n").warnings == ["no line items found"]


def test_malformed_amount_is_reported() -> None:
    invoice = extract("Total 1,2345.00 EUR\n")
    assert invoice.total is None
    assert "could not read the amount '1,2345.00 EUR' in 'Total 1,2345.00 EUR'" in invoice.warnings


@pytest.mark.parametrize("shape", ["-{}", "({})", "{}-", "\u2212{}", "\u2013{}"])
def test_credit_note_keeps_its_sign(shape: str) -> None:
    refund, tax, total = (shape.format(value) for value in ("70.00", "14.00", "84.00"))
    invoice = extract(f"Description  Amount\nRefund  {refund}\nSubtotal  {refund}\nVAT (20%)  {tax}\nTotal  {total} EUR\n")
    assert rows(invoice) == [("Refund", None, None, "-70.00")]
    assert (invoice.subtotal, invoice.tax, invoice.total) == (
        Decimal("-70.00"),
        Decimal("-14.00"),
        Decimal("-84.00"),
    )
    assert invoice.warnings == ["total -84.00 is negative"]


def test_dash_as_separator_is_not_a_minus() -> None:
    assert extract("Total - 84.00 EUR\n").total == Decimal("84.00")


def test_currency_symbol_after_the_amount() -> None:
    invoice = extract("Description  Qty  Unit Price  Amount\nWidget  1  5,00 \u20ac  5,00 \u20ac\nTotal 5,00 \u20ac\n")
    assert rows(invoice) == [("Widget", "1", "5.00", "5.00")]
