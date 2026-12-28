"""Consistency checks. Problems are returned as warnings, never raised."""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from invoice_extractor.models import Invoice

TOLERANCE = Decimal("0.01")
TAX_TOLERANCE = Decimal("0.02")
EARLIEST_PLAUSIBLE_YEAR = 2000
_CENT = Decimal("0.01")


def _fmt(value: Decimal) -> str:
    return str(value.quantize(_CENT, rounding=ROUND_HALF_UP))


def validate_invoice(invoice: Invoice, today: date | None = None) -> list[str]:
    """Return human-readable warnings for ``invoice``.

    Checks: required fields are present, each row's quantity x unit price
    equals its amount, rows add up to the subtotal, subtotal - discount +
    shipping + tax equals the total, the tax matches its stated rate, and the
    dates are plausible.
    """
    today = today or date.today()
    warnings: list[str] = []

    for field_name, label in (
        ("invoice_number", "invoice number"),
        ("invoice_date", "invoice date"),
        ("vendor", "vendor"),
        ("currency", "currency"),
        ("total", "total"),
    ):
        if getattr(invoice, field_name) is None:
            warnings.append(f"{label} not found")
    if not invoice.line_items:
        warnings.append("no line items found")

    for number, item in enumerate(invoice.line_items, start=1):
        if item.quantity is None or item.unit_price is None:
            continue
        expected = item.quantity * item.unit_price
        if abs(expected - item.amount) > TOLERANCE:
            warnings.append(
                f"line {number}: {item.quantity} x {_fmt(item.unit_price)} = {_fmt(expected)}, "
                f"but the amount is {_fmt(item.amount)}"
            )

    line_sum = sum((item.amount for item in invoice.line_items), Decimal(0))
    if invoice.line_items and invoice.subtotal is not None:
        if abs(line_sum - invoice.subtotal) > TOLERANCE:
            warnings.append(
                f"line items add up to {_fmt(line_sum)}, but the subtotal is {_fmt(invoice.subtotal)}"
            )

    base = invoice.subtotal if invoice.subtotal is not None else (line_sum if invoice.line_items else None)
    discount = invoice.discount or Decimal(0)
    shipping = invoice.shipping or Decimal(0)
    tax = invoice.tax or Decimal(0)

    if base is not None and invoice.total is not None:
        expected_total = base - discount + shipping + tax
        if abs(expected_total - invoice.total) > TOLERANCE:
            parts = [f"subtotal {_fmt(base)}"]
            if invoice.discount is not None:
                parts.append(f"- discount {_fmt(discount)}")
            if invoice.shipping is not None:
                parts.append(f"+ shipping {_fmt(shipping)}")
            if invoice.tax is not None:
                parts.append(f"+ tax {_fmt(tax)}")
            warnings.append(
                f"totals do not add up: {' '.join(parts)} = {_fmt(expected_total)}, "
                f"but the total is {_fmt(invoice.total)}"
            )

    if base is not None and invoice.tax is not None and invoice.tax_rate is not None:
        rate = invoice.tax_rate / Decimal(100)
        # Which amounts are taxable varies, so accept any of the usual bases.
        bases = {base, base - discount, base - discount + shipping}
        if all(abs(candidate * rate - invoice.tax) > TAX_TOLERANCE for candidate in bases):
            warnings.append(
                f"tax {_fmt(invoice.tax)} does not match {invoice.tax_rate}% of "
                f"{_fmt(base - discount)} ({_fmt((base - discount) * rate)})"
            )

    if invoice.invoice_date is not None:
        if invoice.invoice_date > today:
            warnings.append(f"invoice date {invoice.invoice_date.isoformat()} is in the future")
        if invoice.invoice_date.year < EARLIEST_PLAUSIBLE_YEAR:
            warnings.append(f"invoice date {invoice.invoice_date.isoformat()} is implausibly old")
    if invoice.invoice_date is not None and invoice.due_date is not None:
        if invoice.due_date < invoice.invoice_date:
            warnings.append(
                f"due date {invoice.due_date.isoformat()} is before the invoice date "
                f"{invoice.invoice_date.isoformat()}"
            )
    if invoice.total is not None and invoice.total < 0:
        warnings.append(f"total {_fmt(invoice.total)} is negative")

    return warnings
