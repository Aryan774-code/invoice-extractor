"""Consistency checks. Problems are returned as warnings, never raised."""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from invoice_extractor.models import Invoice, LineItem, TaxLine

TOLERANCE = Decimal("0.01")
TAX_TOLERANCE = Decimal("0.02")
EARLIEST_PLAUSIBLE_YEAR = 2000
_CENT = Decimal("0.01")
_PERCENT = Decimal("0.01")


def _fmt(value: Decimal) -> str:
    return str(value.quantize(_CENT, rounding=ROUND_HALF_UP))


def _after_discount(item: LineItem) -> Decimal | None:
    """Return quantity x unit price less the row's own discount, if it has both numbers."""
    if item.quantity is None or item.unit_price is None:
        return None
    gross = item.quantity * item.unit_price
    if item.discount is not None:
        return gross - item.discount
    if item.discount_rate is not None:
        return gross - gross * item.discount_rate * _PERCENT
    return gross


def _row_tax(item: LineItem, net: Decimal) -> Decimal | None:
    if item.tax is not None:
        return item.tax
    return net * item.tax_rate * _PERCENT if item.tax_rate is not None else None


def _is_close(item: LineItem, expected: Decimal) -> bool:
    has_rate = item.discount_rate is not None or item.tax_rate is not None
    return abs(expected - item.amount) <= (TAX_TOLERANCE if has_rate else TOLERANCE)


def row_adds_up(item: LineItem) -> bool:
    """Whether the amount follows from quantity, unit price, discount and (optionally) tax."""
    net = _after_discount(item)
    if net is None:
        return False
    tax = _row_tax(item, net)
    return _is_close(item, net) or (tax is not None and _is_close(item, net + tax))


def _net_amount(item: LineItem) -> Decimal:
    """Return the row's amount without tax, which is what a subtotal adds up."""
    net = _after_discount(item)
    if net is None or _is_close(item, net) or not row_adds_up(item):
        return item.amount
    return net.quantize(_CENT, rounding=ROUND_HALF_UP)


def _check_row(item: LineItem, number: int) -> list[str]:
    expected = _after_discount(item)
    if expected is None or item.unit_price is None or row_adds_up(item):
        return []
    sums = f"{item.quantity} x {_fmt(item.unit_price)}"
    if item.discount is not None:
        sums += f" - discount {_fmt(item.discount)}"
    elif item.discount_rate is not None:
        sums += f" - discount {item.discount_rate}%"
    return [f"line {number}: {sums} = {_fmt(expected)}, but the amount is {_fmt(item.amount)}"]


def _check_taxes(invoice: Invoice, base: Decimal | None, bases: set[Decimal], shown_base: Decimal) -> list[str]:
    """Check every tax line against its rate, and their sum against a stated total tax.

    A tax that appears once (VAT, or CGST next to SGST) must match its rate on
    the whole invoice. For one tax at several rates only the parts taxed at
    each rate are known to add up, so those are compared with the subtotal.
    """
    warnings: list[str] = []
    taxes = invoice.taxes
    if not taxes and invoice.tax is not None:
        taxes = [TaxLine("tax", invoice.tax, invoice.tax_rate)]
    several = len(taxes) > 1

    added_up = sum((line.amount for line in taxes), Decimal(0))
    if invoice.tax is not None and abs(added_up - invoice.tax) > TOLERANCE:
        warnings.append(f"tax lines add up to {_fmt(added_up)}, but the total tax is {_fmt(invoice.tax)}")

    by_label: dict[str, list[TaxLine]] = {}
    for line in taxes:
        name = f"{line.label} " if several else "tax "
        if line.taxable_amount is not None and line.rate is not None:
            expected = line.taxable_amount * line.rate * _PERCENT
            if abs(expected - line.amount) > TAX_TOLERANCE:
                warnings.append(
                    f"{name}{_fmt(line.amount)} does not match {line.rate}% of "
                    f"{_fmt(line.taxable_amount)} ({_fmt(expected)})"
                )
                continue
        by_label.setdefault(line.label.lower(), []).append(line)
    if base is None:
        return warnings

    for lines in by_label.values():
        if len(lines) == 1:
            line = lines[0]
            if line.rate is None or line.taxable_amount is not None:
                continue
            rate = line.rate * _PERCENT
            # Which amounts are taxable varies, so accept any of the usual bases.
            if all(abs(candidate * rate - line.amount) > TAX_TOLERANCE for candidate in bases):
                warnings.append(
                    f"{line.label if several else 'tax'} {_fmt(line.amount)} does not match "
                    f"{line.rate}% of {_fmt(shown_base)} ({_fmt(shown_base * rate)})"
                )
            continue
        parts: list[Decimal] = []
        slack = TOLERANCE
        for line in lines:
            if line.taxable_amount is not None:
                parts.append(line.taxable_amount)
            elif line.rate:
                parts.append(line.amount / (line.rate * _PERCENT))
                slack += TOLERANCE / (line.rate * _PERCENT)
        # A zero-rated or rate-less line leaves its part unknown; then only too much is an error.
        complete = len(parts) == len(lines)
        taxed = sum(parts, Decimal(0))
        gaps = [abs(taxed) - abs(candidate) for candidate in bases]
        if all(gap > slack or (complete and gap < -slack) for gap in gaps):
            warnings.append(
                f"the {lines[0].label} lines imply a taxed amount of {_fmt(taxed)}, "
                f"but the subtotal is {_fmt(shown_base)}"
            )
    return warnings


def validate_invoice(invoice: Invoice, today: date | None = None) -> list[str]:
    """Return human-readable warnings for ``invoice``.

    Checks: required fields are present, each row's quantity x unit price
    (less its own discount) equals its amount, rows add up to the subtotal,
    subtotal - discount + shipping + tax equals the total, each tax line
    matches its stated rate, the tax lines add up to a stated total tax, and
    the dates are plausible.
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
        warnings.extend(_check_row(item, number))

    line_sum = sum((_net_amount(item) for item in invoice.line_items), Decimal(0))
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

    if invoice.tax is not None:
        shown_base = (base or Decimal(0)) - discount
        bases = {shown_base, shown_base + discount, shown_base + shipping}
        warnings.extend(_check_taxes(invoice, base, bases, shown_base))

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
