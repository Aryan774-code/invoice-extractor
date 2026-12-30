"""Dataclasses describing an extracted invoice."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

#: Values of ``Invoice.document_type``.
DOCUMENT_TYPES = ("invoice", "credit_note")


def _number(value: Decimal | None) -> float | None:
    return float(value) if value is not None else None


def _iso(value: date | None) -> str | None:
    return value.isoformat() if value is not None else None


@dataclass
class LineItem:
    """One row of the invoice's item table.

    The fields after ``unit_price`` stay ``None`` unless the table has a column
    for them. Rates are percentages.
    """

    description: str
    amount: Decimal
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    sku: str | None = None
    discount: Decimal | None = None
    discount_rate: Decimal | None = None
    tax: Decimal | None = None
    tax_rate: Decimal | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable view; the optional columns only when present."""
        data: dict[str, Any] = {
            "description": self.description,
            "quantity": _number(self.quantity),
            "unit_price": _number(self.unit_price),
            "amount": _number(self.amount),
        }
        extras = {
            "sku": self.sku,
            "discount": _number(self.discount),
            "discount_rate_percent": _number(self.discount_rate),
            "tax": _number(self.tax),
            "tax_rate_percent": _number(self.tax_rate),
        }
        data.update({key: value for key, value in extras.items() if value is not None})
        return data


@dataclass
class TaxLine:
    """One tax line of the totals block, such as ``CGST @ 9%  90.00``."""

    label: str
    amount: Decimal
    rate: Decimal | None = None
    taxable_amount: Decimal | None = None  #: the base, when the line states it

    def to_dict(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "rate_percent": _number(self.rate),
            "taxable_amount": _number(self.taxable_amount),
            "amount": _number(self.amount),
        }


@dataclass
class Invoice:
    """Everything extracted from one document.

    Every field is optional: a value the heuristics could not find is ``None``
    and is reported in ``warnings`` rather than guessed. ``tax`` is the sum of
    ``taxes``; ``tax_rate`` is only set when there is a single tax line.

    ``document_type`` is ``"invoice"`` or ``"credit_note"``. ``tax_inclusive``
    is true when the tax lines say the tax is already part of the total
    ("VAT included"). ``rounding`` is a signed "Round off" line.

    ``withholding`` is tax the customer keeps back (TDS, withholding tax),
    always without a sign and never part of ``tax``; ``amount_payable`` is what
    the document says is left to pay after it. ``reverse_charge`` is true when
    a note says the customer accounts for the tax, false when the document
    says it does not apply, and ``None`` when it says nothing.
    """

    source: str = ""
    invoice_number: str | None = None
    invoice_date: date | None = None
    due_date: date | None = None
    vendor: str | None = None
    customer: str | None = None
    currency: str | None = None
    line_items: list[LineItem] = field(default_factory=list)
    subtotal: Decimal | None = None
    discount: Decimal | None = None
    shipping: Decimal | None = None
    tax: Decimal | None = None
    tax_rate: Decimal | None = None
    total: Decimal | None = None
    warnings: list[str] = field(default_factory=list)
    taxes: list[TaxLine] = field(default_factory=list)
    document_type: str = "invoice"
    tax_inclusive: bool = False
    rounding: Decimal | None = None
    withholding: Decimal | None = None
    withholding_rate: Decimal | None = None  #: only when there is one withholding line
    withholding_label: str | None = None
    withholding_base: Decimal | None = None  #: the amount it was computed on, when the line states it
    amount_payable: Decimal | None = None
    reverse_charge: bool | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable view (amounts as numbers, dates as ISO).

        The keys and their types are described by
        :func:`invoice_extractor.schema.invoice_schema`. The withholding and
        reverse-charge keys are only there when the document has such a line.
        """
        data = {
            "source": self.source,
            "document_type": self.document_type,
            "invoice_number": self.invoice_number,
            "invoice_date": _iso(self.invoice_date),
            "due_date": _iso(self.due_date),
            "vendor": self.vendor,
            "customer": self.customer,
            "currency": self.currency,
            "line_items": [item.to_dict() for item in self.line_items],
            "subtotal": _number(self.subtotal),
            "discount": _number(self.discount),
            "shipping": _number(self.shipping),
            "tax": _number(self.tax),
            "tax_rate_percent": _number(self.tax_rate),
            "tax_inclusive": self.tax_inclusive,
            "taxes": [line.to_dict() for line in self.taxes],
            "rounding": _number(self.rounding),
            "total": _number(self.total),
            "warnings": list(self.warnings),
        }
        noted = {
            "withholding": _number(self.withholding),
            "withholding_rate_percent": _number(self.withholding_rate),
            "withholding_label": self.withholding_label,
            "withholding_base": _number(self.withholding_base),
            "amount_payable": _number(self.amount_payable),
            "reverse_charge": self.reverse_charge,
        }
        # All six or none: only for a document with a withholding line or a reverse-charge note.
        if any(value is not None for value in noted.values()):
            data.update(noted)
        return data
