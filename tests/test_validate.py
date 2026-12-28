from __future__ import annotations

from datetime import date
from decimal import Decimal

from invoice_extractor.models import Invoice, LineItem
from invoice_extractor.validate import validate_invoice

from .conftest import TODAY


def good_invoice() -> Invoice:
    return Invoice(
        source="x.txt",
        invoice_number="1",
        invoice_date=date(2026, 12, 1),
        due_date=date(2026, 12, 31),
        vendor="Example Vendor",
        currency="USD",
        line_items=[
            LineItem("Widget", Decimal("20.00"), Decimal("2"), Decimal("10.00")),
            LineItem("Setup fee", Decimal("30.00")),
        ],
        subtotal=Decimal("50.00"),
        tax=Decimal("5.00"),
        tax_rate=Decimal("10"),
        total=Decimal("55.00"),
    )


def test_consistent_invoice_has_no_warnings() -> None:
    assert validate_invoice(good_invoice(), today=TODAY) == []


def test_line_arithmetic() -> None:
    invoice = good_invoice()
    invoice.line_items[0].unit_price = Decimal("12.00")
    assert validate_invoice(invoice, today=TODAY) == [
        "line 1: 2 x 12.00 = 24.00, but the amount is 20.00"
    ]


def test_lines_versus_subtotal() -> None:
    invoice = good_invoice()
    invoice.line_items.pop()
    assert validate_invoice(invoice, today=TODAY) == [
        "line items add up to 20.00, but the subtotal is 50.00"
    ]


def test_totals_with_discount_and_shipping() -> None:
    invoice = good_invoice()
    invoice.discount = Decimal("10.00")
    invoice.shipping = Decimal("4.00")
    invoice.tax = Decimal("4.00")  # 10% of (50 - 10)
    invoice.total = Decimal("48.00")
    assert validate_invoice(invoice, today=TODAY) == []

    invoice.total = Decimal("58.00")
    assert validate_invoice(invoice, today=TODAY) == [
        "totals do not add up: subtotal 50.00 - discount 10.00 + shipping 4.00 + tax 4.00 = 48.00, "
        "but the total is 58.00"
    ]


def test_one_cent_rounding_is_tolerated() -> None:
    invoice = good_invoice()
    invoice.total = Decimal("55.01")
    assert validate_invoice(invoice, today=TODAY) == []


def test_tax_rate_mismatch() -> None:
    invoice = good_invoice()
    invoice.tax = Decimal("9.00")
    invoice.total = Decimal("59.00")
    assert validate_invoice(invoice, today=TODAY) == [
        "tax 9.00 does not match 10% of 50.00 (5.00)"
    ]


def test_subtotal_falls_back_to_line_sum() -> None:
    invoice = good_invoice()
    invoice.subtotal = None
    invoice.total = Decimal("70.00")
    assert validate_invoice(invoice, today=TODAY) == [
        "totals do not add up: subtotal 50.00 + tax 5.00 = 55.00, but the total is 70.00"
    ]


def test_date_sanity() -> None:
    invoice = good_invoice()
    invoice.invoice_date = date(2027, 3, 1)
    invoice.due_date = date(2027, 2, 1)
    assert validate_invoice(invoice, today=TODAY) == [
        "invoice date 2027-03-01 is in the future",
        "due date 2027-02-01 is before the invoice date 2027-03-01",
    ]

    invoice.invoice_date, invoice.due_date = date(1999, 12, 31), None
    assert validate_invoice(invoice, today=TODAY) == ["invoice date 1999-12-31 is implausibly old"]


def test_negative_total() -> None:
    invoice = Invoice(
        invoice_number="CN-1",
        invoice_date=date(2026, 12, 1),
        vendor="V",
        currency="USD",
        line_items=[LineItem("Credit", Decimal("-20.00"))],
        total=Decimal("-20.00"),
    )
    assert validate_invoice(invoice, today=TODAY) == ["total -20.00 is negative"]
