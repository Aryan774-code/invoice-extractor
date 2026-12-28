"""Builders shared by the tests that need a small invoice around one detail."""

from __future__ import annotations

from invoice_extractor import Invoice, extract_invoice

from .conftest import TODAY

HEAD = "Acme Ltd\nInvoice No: 1\nDate: 2026-12-01\n"


def extract(body: str, head: str = HEAD) -> Invoice:
    return extract_invoice(head + body, today=TODAY)


def rows(invoice: Invoice) -> list[tuple[str, str | None, str | None, str]]:
    """Return the items as text, so that expected values are easy to read."""
    return [
        (
            item.description,
            None if item.quantity is None else str(item.quantity),
            None if item.unit_price is None else str(item.unit_price),
            str(item.amount),
        )
        for item in invoice.line_items
    ]
