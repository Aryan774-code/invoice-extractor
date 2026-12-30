"""Consistency checks. Problems are returned as warnings, never raised."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from invoice_extractor.amounts import MAX_AMOUNT_DIGITS, minor_unit
from invoice_extractor.models import Invoice, LineItem, TaxLine
from invoice_extractor.withholding import check_withholding, other_totals

#: Tolerances for a currency with cents. Sums may be off by one minor unit and
#: anything computed from a rate by two; ``validate_invoice`` scales both to the
#: currency's minor unit (1 and 2 yen for JPY).
TOLERANCE = Decimal("0.01")
TAX_TOLERANCE = Decimal("0.02")
EARLIEST_PLAUSIBLE_YEAR = 2000
_CENT = Decimal("0.01")
_PERCENT = Decimal("0.01")
_TOO_LARGE = Decimal(10) ** MAX_AMOUNT_DIGITS


def _fmt(value: Decimal, unit: Decimal = _CENT) -> str:
    try:
        return str(value.quantize(unit, rounding=ROUND_HALF_UP))
    except InvalidOperation:  # more digits than the decimal context holds
        return str(value)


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


def _is_close(item: LineItem, expected: Decimal, unit: Decimal = _CENT) -> bool:
    has_rate = item.discount_rate is not None or item.tax_rate is not None
    return abs(expected - item.amount) <= (2 * unit if has_rate else unit)


def row_adds_up(item: LineItem, unit: Decimal = _CENT) -> bool:
    """Whether the amount follows from quantity, unit price, discount and (optionally) tax.

    ``unit`` is the currency's minor unit, which sets the rounding allowed.
    """
    net = _after_discount(item)
    if net is None:
        return False
    tax = _row_tax(item, net)
    return _is_close(item, net, unit) or (tax is not None and _is_close(item, net + tax, unit))


def _net_amount(item: LineItem, unit: Decimal = _CENT) -> Decimal:
    """Return the row's amount without tax, which is what a subtotal adds up."""
    net = _after_discount(item)
    if net is None or _is_close(item, net, unit) or not row_adds_up(item, unit):
        return item.amount
    return net.quantize(unit, rounding=ROUND_HALF_UP)


def _check_row(item: LineItem, number: int, unit: Decimal = _CENT, credit: bool = False) -> list[str]:
    expected = _after_discount(item)
    if expected is None or item.unit_price is None or row_adds_up(item, unit):
        return []
    # A credit note may print the quantity as it was sold and only the amount as negative.
    if credit and row_adds_up(replace(item, amount=-item.amount), unit):
        return []
    sums = f"{item.quantity} x {_fmt(item.unit_price, unit)}"
    if item.discount is not None:
        sums += f" - discount {_fmt(item.discount, unit)}"
    elif item.discount_rate is not None:
        sums += f" - discount {item.discount_rate}%"
    return [f"line {number}: {sums} = {_fmt(expected, unit)}, but the amount is {_fmt(item.amount, unit)}"]


def _too_large(invoice: Invoice) -> list[str]:
    """Name the amounts with more digits than any real invoice has.

    Such a value is usually an account or reference number on a totals line.
    It is kept, but none of the arithmetic checks can be trusted with it.
    """
    named: list[tuple[str, Decimal | None]] = [
        ("subtotal", invoice.subtotal),
        ("discount", invoice.discount),
        ("shipping", invoice.shipping),
        ("tax", invoice.tax),
        ("rounding", invoice.rounding),
        ("total", invoice.total),
        ("withholding", invoice.withholding),
        ("amount payable", invoice.amount_payable),
    ]
    for number, item in enumerate(invoice.line_items, start=1):
        named += [(f"line {number} amount", item.amount), (f"line {number} unit price", item.unit_price)]
    return [
        f"{name} has more than {MAX_AMOUNT_DIGITS} digits and is probably not an amount"
        for name, value in named
        if value is not None and abs(value) >= _TOO_LARGE
    ]


def _check_taxes(
    invoice: Invoice, base: Decimal | None, bases: set[Decimal], shown_base: Decimal, unit: Decimal = _CENT
) -> list[str]:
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
    if invoice.tax is not None and abs(added_up - invoice.tax) > unit:
        warnings.append(f"tax lines add up to {_fmt(added_up, unit)}, but the total tax is {_fmt(invoice.tax, unit)}")

    by_label: dict[str, list[TaxLine]] = {}
    for line in taxes:
        name = f"{line.label} " if several else "tax "
        if line.taxable_amount is not None and line.rate is not None:
            expected = line.taxable_amount * line.rate * _PERCENT
            if abs(expected - line.amount) > 2 * unit:
                warnings.append(
                    f"{name}{_fmt(line.amount, unit)} does not match {line.rate}% of "
                    f"{_fmt(line.taxable_amount, unit)} ({_fmt(expected, unit)})"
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
            if all(abs(candidate * rate - line.amount) > 2 * unit for candidate in bases):
                warnings.append(
                    f"{line.label if several else 'tax'} {_fmt(line.amount, unit)} does not match "
                    f"{line.rate}% of {_fmt(shown_base, unit)} ({_fmt(shown_base * rate, unit)})"
                )
            continue
        parts: list[Decimal] = []
        slack = unit
        for line in lines:
            if line.taxable_amount is not None:
                parts.append(line.taxable_amount)
            elif line.rate:
                parts.append(line.amount / (line.rate * _PERCENT))
                slack += unit / (line.rate * _PERCENT)
        # A zero-rated or rate-less line leaves its part unknown; then only too much is an error.
        complete = len(parts) == len(lines)
        taxed = sum(parts, Decimal(0))
        gaps = [abs(taxed) - abs(candidate) for candidate in bases]
        if all(gap > slack or (complete and gap < -slack) for gap in gaps):
            warnings.append(
                f"the {lines[0].label} lines imply a taxed amount of {_fmt(taxed, unit)}, "
                f"but the subtotal is {_fmt(shown_base, unit)}"
            )
    return warnings


def validate_invoice(invoice: Invoice, today: date | None = None) -> list[str]:
    """Return human-readable warnings for ``invoice``.

    Checks: required fields are present, each row's quantity x unit price
    (less its own discount) equals its amount (on a credit note also with the
    opposite sign), rows add up to the subtotal,
    subtotal - discount + shipping + tax + rounding equals the total, each tax
    line matches its stated rate, the tax lines add up to a stated total tax,
    and the dates are plausible.

    Sums may differ by one minor unit of the invoice's currency (a cent, or a
    whole yen for JPY) and values computed from a rate by two. On a credit
    note the amounts are negative: a discount then reduces the credit, and a
    negative total is not reported. Tax marked as included in the total is
    not added to it again.
    """
    today = today or date.today()
    unit = minor_unit(invoice.currency)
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

    too_large = _too_large(invoice)
    warnings.extend(too_large)
    if not too_large:
        warnings.extend(_check_sums(invoice, unit))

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
    is_credit = invoice.document_type == "credit_note"
    if invoice.total is not None and invoice.total < 0 and not is_credit and not too_large:
        warnings.append(f"total {_fmt(invoice.total, unit)} is negative")

    return warnings


def _check_sums(invoice: Invoice, unit: Decimal) -> list[str]:
    """Check the rows, the subtotal, the taxes and the total against each other."""
    warnings: list[str] = []
    for number, item in enumerate(invoice.line_items, start=1):
        warnings.extend(_check_row(item, number, unit, credit=invoice.document_type == "credit_note"))

    line_sum = sum((_net_amount(item, unit) for item in invoice.line_items), Decimal(0))
    if invoice.line_items and invoice.subtotal is not None:
        if abs(line_sum - invoice.subtotal) > unit:
            warnings.append(
                f"line items add up to {_fmt(line_sum, unit)}, "
                f"but the subtotal is {_fmt(invoice.subtotal, unit)}"
            )

    base = invoice.subtotal if invoice.subtotal is not None else (line_sum if invoice.line_items else None)
    # The discount is stored without a sign. It reduces the base, so on a
    # credit note (negative base) it makes the credit smaller.
    discount = invoice.discount or Decimal(0)
    if base is not None and base < 0:
        discount = -discount
    shipping = invoice.shipping or Decimal(0)
    tax = invoice.tax or Decimal(0)
    rounding = invoice.rounding or Decimal(0)

    if base is not None and invoice.total is not None:
        before_tax = base - discount + shipping + rounding
        expected_total = before_tax + tax
        # Included tax is part of the total; whether the subtotal holds it too varies.
        accepted = [expected_total, before_tax] if invoice.tax_inclusive else [expected_total]
        accepted += other_totals(invoice, accepted, before_tax)
        if all(abs(candidate - invoice.total) > unit for candidate in accepted):
            parts = [f"subtotal {_fmt(base, unit)}"]
            if invoice.discount is not None:
                parts.append(f"{'+' if discount < 0 else '-'} discount {_fmt(abs(discount), unit)}")
            if invoice.shipping is not None:
                parts.append(f"+ shipping {_fmt(shipping, unit)}")
            if invoice.tax is not None and not invoice.tax_inclusive:
                parts.append(f"+ tax {_fmt(tax, unit)}")
            if invoice.rounding is not None:
                parts.append(f"{'-' if rounding < 0 else '+'} rounding {_fmt(abs(rounding), unit)}")
            shown_total = before_tax if invoice.tax_inclusive else expected_total
            included = f" (tax {_fmt(tax, unit)} included)" if invoice.tax_inclusive else ""
            warnings.append(
                f"totals do not add up: {' '.join(parts)} = {_fmt(shown_total, unit)}{included}, "
                f"but the total is {_fmt(invoice.total, unit)}"
            )

    if invoice.tax is not None:
        shown_base = (base or Decimal(0)) - discount
        bases = {shown_base, shown_base + discount, shown_base + shipping}
        if invoice.tax_inclusive:
            # The rate applies to the amount before tax, which the base may already contain.
            bases |= {candidate - tax for candidate in bases}
        warnings.extend(_check_taxes(invoice, base, bases, shown_base, unit))
    warnings.extend(check_withholding(invoice, None if base is None else base - discount + shipping + rounding, unit))
    return warnings
