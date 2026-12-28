"""PDF support. The real-PDF test is skipped when pdfplumber is not installed."""

from __future__ import annotations

import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from invoice_extractor import extract_invoice
from invoice_extractor.cli import process_path
from invoice_extractor.reader import PdfSupportMissing, read_pdf

from .conftest import TODAY, build_pdf

PDF_LINES = [
    "Tidewater Logistics Inc.",
    "500 Dockside Avenue, Port Meridian",
    "",
    "Invoice No: TL-90001",
    "Invoice Date: 2026-12-10",
    "Due Date: 2027-01-09",
    "Bill To: Example Corp",
    "",
    "Description                 Qty   Unit Price    Amount",
    "Pallet freight, zone A        2      $150.00   $300.00",
    "Fuel surcharge (flat)         1       $20.00    $20.00",
    "",
    "Subtotal                                       $320.00",
    "Sales Tax (5%)                                  $16.00",
    "Total                                          $336.00",
]


def test_pdf_text_layer_is_extracted(tmp_path: Path) -> None:
    pytest.importorskip("pdfplumber")
    path = tmp_path / "invoice.pdf"
    path.write_bytes(build_pdf(PDF_LINES))

    invoice = extract_invoice(read_pdf(path), source=path.name, today=TODAY)

    assert invoice.invoice_number == "TL-90001"
    assert invoice.vendor == "Tidewater Logistics Inc."
    assert invoice.customer == "Example Corp"
    assert (invoice.invoice_date, invoice.due_date) == (date(2026, 12, 10), date(2027, 1, 9))
    assert invoice.currency == "USD"
    assert [(i.description, i.quantity, i.amount) for i in invoice.line_items] == [
        ("Pallet freight, zone A", Decimal("2"), Decimal("300.00")),
        ("Fuel surcharge (flat)", Decimal("1"), Decimal("20.00")),
    ]
    assert (invoice.subtotal, invoice.tax, invoice.total) == (
        Decimal("320.00"),
        Decimal("16.00"),
        Decimal("336.00"),
    )
    assert invoice.warnings == []


def test_missing_pdfplumber_gives_a_clear_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(sys.modules, "pdfplumber", None)  # makes "import pdfplumber" fail
    path = tmp_path / "invoice.pdf"
    path.write_bytes(build_pdf(PDF_LINES))

    with pytest.raises(PdfSupportMissing, match=r"invoice-extractor\[pdf\]"):
        read_pdf(path)

    invoices, skipped = process_path(path)
    assert invoices == []
    assert len(skipped) == 1 and skipped[0].startswith("invoice.pdf: skipped (PDF support needs")
