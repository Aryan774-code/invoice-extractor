"""Serialise extracted invoices to JSON and CSV."""

from __future__ import annotations

import csv
import io
import json
from decimal import Decimal

from invoice_extractor.models import Invoice, TaxLine

CSV_COLUMNS = [
    "source", "invoice_number", "invoice_date", "due_date", "vendor", "customer", "currency",
    "line_no", "description", "quantity", "unit_price", "amount",
    "subtotal", "discount", "shipping", "tax", "tax_rate_percent", "total", "warnings",
    "taxes", "sku", "line_discount", "line_discount_percent", "line_tax", "line_tax_percent",
    "document_type", "tax_inclusive", "rounding",
]  # fmt: skip

#: A spreadsheet runs a cell starting with one of these as a formula.
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def to_json(invoices: list[Invoice]) -> str:
    """Return the invoices as a JSON array (pretty-printed, ASCII-safe)."""
    return json.dumps([invoice.to_dict() for invoice in invoices], indent=2) + "\n"


def _text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, bool):
        return "true" if value else "false"
    text = str(value)
    # Text comes from untrusted documents; the quote makes a spreadsheet show it as is.
    # Spreadsheets ignore leading whitespace, so " =1+1" is a formula too.
    if text.startswith(_FORMULA_START) or text.lstrip().startswith(_FORMULA_START):
        return "'" + text
    return text


def _tax_text(line: TaxLine) -> str:
    rate = f" {_text(line.rate)}%" if line.rate is not None else ""
    return f"{line.label}{rate}: {_text(line.amount)}"


def to_csv(invoices: list[Invoice]) -> str:
    """Return a CSV with one row per line item.

    Invoice-level fields are repeated on every row so the file can be filtered
    or pivoted directly. An invoice without line items still gets one row. Text
    that a spreadsheet would run as a formula is prefixed with a single quote.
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
            "; ".join(_tax_text(line) for line in invoice.taxes),
        ]  # fmt: skip
        last = [invoice.document_type, invoice.tax_inclusive, invoice.rounding]
        rows = [
            (
                [number, item.description, item.quantity, item.unit_price, item.amount],
                [item.sku, item.discount, item.discount_rate, item.tax, item.tax_rate],
            )
            for number, item in enumerate(invoice.line_items, start=1)
        ] or [([None] * 5, [None] * 5)]
        for row, extras in rows:
            writer.writerow([_text(value) for value in (*head, *row, *tail, *extras, *last)])
    return buffer.getvalue()
