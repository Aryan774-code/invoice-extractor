"""PDF support. The real-PDF test is skipped when pdfplumber is not installed."""

from __future__ import annotations

import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from invoice_extractor import extract_invoice
from invoice_extractor.cli import process_path
from invoice_extractor.reader import PdfSupportMissing, UnreadableFile, read_pdf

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

    with pytest.raises(PdfSupportMissing, match=r"run: pip install pdfplumber$"):
        read_pdf(path)

    invoices, skipped = process_path(path)
    assert invoices == []
    assert len(skipped) == 1 and skipped[0].startswith("invoice.pdf: skipped (PDF support needs")


def test_damaged_pdf_is_skipped(tmp_path: Path) -> None:
    pytest.importorskip("pdfplumber")
    (tmp_path / "broken.pdf").write_bytes(b"not a pdf")
    (tmp_path / "good.pdf").write_bytes(build_pdf(PDF_LINES))
    with pytest.raises(UnreadableFile, match="not a readable PDF"):
        read_pdf(tmp_path / "broken.pdf")
    invoices, skipped = process_path(tmp_path)
    assert [invoice.source for invoice in invoices] == ["good.pdf"]
    assert len(skipped) == 1 and skipped[0].startswith("broken.pdf: skipped (not a readable PDF")


def test_pdf_with_extra_columns_and_two_taxes(tmp_path: Path) -> None:
    pytest.importorskip("pdfplumber")
    path = tmp_path / "gst.pdf"
    path.write_bytes(
        build_pdf(
            [
                "Example Traders",
                "Tax Invoice No: GT-7",
                "Invoice Date: 01-Dec-2026",
                "SKU     Description      Qty   Unit Price   Discount    Amount",
                "CH-1    Office chair       2    61,728.00     456.00   1,23,000.00",
                "Subtotal                                               1,23,000.00",
                "CGST @ 9%                                                11,070.00",
                "SGST @ 9%                                                11,070.00",
                "Total                                              INR 1,45,140.00",
            ]
        )
    )
    invoice = extract_invoice(read_pdf(path), source=path.name, today=TODAY)
    item = invoice.line_items[0]
    assert (item.sku, item.description, item.discount) == ("CH-1", "Office chair", Decimal("456.00"))
    assert [line.label for line in invoice.taxes] == ["CGST", "SGST"]
    assert (invoice.tax, invoice.total) == (Decimal("22140.00"), Decimal("145140.00"))
    assert (invoice.invoice_number, invoice.currency, invoice.warnings) == ("GT-7", "INR", [])


TABLE = [
    "",
    "Description                 Qty   Unit Price    Amount",
    "Pallet freight, zone A        2      $150.00   $300.00",
    "Total                                          $300.00",
]


@pytest.mark.parametrize(
    "header",
    [
        [
            "Acme Ltd",
            "Bill To:                      Invoice Number: INV-2041",
            "Harbour Ltd                   Invoice Date: 1 December 2026",
            "14 Harbour Lane               Due Date: 31 December 2026",
        ],
        [
            "Acme Ltd",
            "Invoice Number: INV-2041            Bill To:",
            "Invoice Date: 1 December 2026       Harbour Ltd",
            "Due Date: 31 December 2026          14 Harbour Lane",
        ],
        [
            "INVOICE",
            "From:               Bill To:            Invoice Number: INV-2041",
            "Acme Ltd            Harbour Ltd         Invoice Date: 1 December 2026",
            "2 Quay Street       14 Harbour Lane     Due Date: 31 December 2026",
        ],
        [
            "Acme Ltd",
            "Bill To: Harbour Ltd",
            "Invoice Number       Invoice Date         Due Date",
            "INV-2041             1 December 2026      31 December 2026",
        ],
        # One column was right before.
        [
            "Acme Ltd",
            "Invoice Number: INV-2041",
            "Invoice Date: 1 December 2026",
            "Due Date: 31 December 2026",
            "Bill To: Harbour Ltd",
        ],
    ],
    ids=["dates on the right", "customer on the right", "three columns", "labels in a row", "one column"],
)
def test_the_columns_of_a_pdf_header_stay_apart(tmp_path: Path, header: list[str]) -> None:
    pytest.importorskip("pdfplumber")
    path = tmp_path / "columns.pdf"
    path.write_bytes(build_pdf(header + TABLE))

    invoice = extract_invoice(read_pdf(path), today=TODAY)

    assert (invoice.vendor, invoice.customer) == ("Acme Ltd", "Harbour Ltd")
    assert invoice.invoice_number == "INV-2041"
    assert (invoice.invoice_date, invoice.due_date) == (date(2026, 12, 1), date(2026, 12, 31))
    assert (len(invoice.line_items), invoice.total) == (1, Decimal("300.00"))


def test_only_the_lines_above_the_table_of_a_pdf_are_spaced(tmp_path: Path) -> None:
    pytest.importorskip("pdfplumber")
    path = tmp_path / "invoice.pdf"
    path.write_bytes(build_pdf([["Acme Ltd          Leeds", *TABLE], ["Bank          12-34-56"]]))
    first, second = read_pdf(path).split("\f")
    assert first.split("\n") == ["Acme Ltd   Leeds", *(" ".join(line.split()) for line in TABLE[1:])]
    assert second == "Bank 12-34-56"


def test_the_columns_beside_the_title_and_bill_to_of_a_pdf(tmp_path: Path) -> None:
    pytest.importorskip("pdfplumber")
    header = [
        "INVOICE                       Acme Ltd",
        "Invoice Number                45 Market Road",
        "INV-2041                      Leeds",
        "Date of issue                 United Kingdom",
        "1 December 2026               Tel 0117 496 0000",
        "Bill To                       info@example.com",
        "Harbour Ltd                   www.example.com",
        "4 Quay Road",
    ]
    path = tmp_path / "invoice.pdf"
    path.write_bytes(build_pdf(header + TABLE))

    invoice = extract_invoice(read_pdf(path), today=TODAY)

    assert (invoice.vendor, invoice.customer) == ("Acme Ltd", "Harbour Ltd")
    assert (invoice.invoice_number, invoice.invoice_date) == ("INV-2041", date(2026, 12, 1))
