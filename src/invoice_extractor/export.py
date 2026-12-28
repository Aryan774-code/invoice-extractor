"""Serialise extracted invoices to JSON and CSV."""

from __future__ import annotations

import csv
import io
import json
from decimal import Decimal

from invoice_extractor.models import Invoice

CSV_COLUMNS = [
    "source", "invoice_number", "invoice_date", "due_date", "vendor", "customer", "currency",
    "line_no", "description", "quantity", "unit_price", "amount",
    "subtotal", "discount", "shipping", "tax", "tax_rate_percent", "total", "warnings",
]  # fmt: skip


def to_json(invoices: list[Invoice]) -> str:
    """Return the invoices as a JSON array (pretty-printed, ASCII-safe)."""
    return json.dumps([invoice.to_dict() for invoice in invoices], indent=2) + "\n"


def _text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, Decimal):
        return format(value, "f")
    return str(value)


def to_csv(invoices: list[Invoice]) -> str:
    """Return a CSV with one row per line item.

    Invoice-level fields are repeated on every row so the file can be filtered
    or pivoted directly. An invoice without line items still gets one row.
    """
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(CSV_COLUMNS)
    for invoice in invoices:
        head = [
            invoice.source, invoice.invoice_number, invoice.invoice_date, invoice.due_date,
            invoice.vendor, invoice.customer, invoice.currency,
        ]  # fmt: skip
        tail = [
            invoice.subtotal, invoice.discount, invoice.shipping, invoice.tax,
            invoice.tax_rate, invoice.total, "; ".join(invoice.warnings),
        ]  # fmt: skip
        rows = [
            [number, item.description, item.quantity, item.unit_price, item.amount]
            for number, item in enumerate(invoice.line_items, start=1)
        ] or [[None, None, None, None, None]]
        for row in rows:
            writer.writerow([_text(value) for value in (*head, *row, *tail)])
    return buffer.getvalue()
