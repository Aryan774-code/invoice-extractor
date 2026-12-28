from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from invoice_extractor import extract_invoice
from invoice_extractor.reader import read_text_file

from .conftest import TODAY


def load(samples_dir: Path, name: str, **kwargs):
    return extract_invoice(read_text_file(samples_dir / name), source=name, today=TODAY, **kwargs)


def test_brightleaf_sample(samples_dir: Path) -> None:
    invoice = load(samples_dir, "brightleaf-INV-2041.txt")
    assert invoice.invoice_number == "INV-2041"
    assert invoice.invoice_date == date(2026, 12, 1)
    assert invoice.due_date == date(2027, 1, 15)
    assert invoice.vendor == "Brightleaf Office Supplies Ltd."
    assert invoice.customer == "Example Corp"
    assert invoice.currency == "EUR"
    assert [(i.description, i.quantity, i.unit_price, i.amount) for i in invoice.line_items] == [
        ("A4 copier paper (box of 5)", Decimal("20"), Decimal("24.50"), Decimal("490.00")),
        ("Ergonomic desk chair", Decimal("3"), Decimal("189.00"), Decimal("567.00")),
        ("Whiteboard markers, assorted", Decimal("10"), Decimal("1.35"), Decimal("13.50")),
    ]
    assert invoice.subtotal == Decimal("1070.50")
    assert (invoice.tax, invoice.tax_rate) == (Decimal("214.10"), Decimal("20"))
    assert invoice.total == Decimal("1284.60")
    assert invoice.warnings == []


def test_european_number_format_sample(samples_dir: Path) -> None:
    invoice = load(samples_dir, "kestrel-cloud-KC-2026-118.txt")
    assert invoice.invoice_number == "KC-2026-118"
    assert invoice.invoice_date == date(2026, 12, 3)  # dotted dates are day first
    assert invoice.due_date == date(2027, 1, 2)
    assert invoice.vendor == "Kestrel Cloud Hosting GmbH"
    assert invoice.currency == "EUR"
    assert invoice.line_items[2].quantity == Decimal("2.5")
    assert invoice.line_items[0].unit_price == Decimal("1250.00")
    assert invoice.subtotal == Decimal("1748.00")
    assert invoice.tax == Decimal("332.12")  # the "VAT No:" line is not mistaken for tax
    assert invoice.total == Decimal("2080.12")
    assert invoice.warnings == []


def test_amount_only_table_with_discount(samples_dir: Path) -> None:
    invoice = load(samples_dir, "marlow-finch-MF-0057.txt")
    assert invoice.invoice_number == "MF-0057"
    assert invoice.vendor == "Marlow & Finch Design Studio"
    assert invoice.customer == "Tidewater Logistics Inc."
    assert invoice.currency == "GBP"
    assert (invoice.invoice_date, invoice.due_date) == (date(2026, 12, 5), date(2027, 1, 4))
    assert [i.amount for i in invoice.line_items] == [Decimal("1200.00"), Decimal("3400.00"), Decimal("650.00")]
    assert all(i.quantity is None and i.unit_price is None for i in invoice.line_items)
    assert invoice.discount == Decimal("250.00")
    assert invoice.total == Decimal("6000.00")
    assert invoice.warnings == []


def test_sample_with_deliberate_errors_reports_warnings(samples_dir: Path) -> None:
    invoice = load(samples_dir, "tidewater-TL-88213.txt")
    assert invoice.invoice_number == "TL-88213"
    assert invoice.currency == "USD"
    assert invoice.line_items[0].description == "Pallet freight, zone B"
    assert invoice.line_items[0].quantity == Decimal("4")
    assert invoice.shipping == Decimal("25.00")
    assert invoice.invoice_date == date(2026, 12, 5)
    assert invoice.warnings == [
        "invoice_date is ambiguous; read as 2026-12-05 (month/day order)",
        "due_date is ambiguous; read as 2027-01-04 (month/day order)",
        "totals do not add up: subtotal 908.75 + shipping 25.00 + tax 77.24 = 1010.99, "
        "but the total is 1015.99",
    ]


def test_dayfirst_changes_ambiguous_dates(samples_dir: Path) -> None:
    invoice = load(samples_dir, "tidewater-TL-88213.txt", dayfirst=True)
    assert invoice.invoice_date == date(2026, 5, 12)
    assert invoice.due_date == date(2027, 4, 1)
    assert "day/month order" in invoice.warnings[0]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Invoice Number: A-100", "A-100"),
        ("INVOICE NO. 2026/0042", "2026/0042"),
        ("Invoice #7781", "7781"),
        ("Inv No: X9", "X9"),
        ("Invoice 55012", "55012"),
        ("Invoice ID: ab-12.", "ab-12"),
        ("Invoice Date: 2026-01-01", None),
        ("Thank you for your invoice payment", None),
    ],
)
def test_invoice_number_patterns(text: str, expected: str | None) -> None:
    assert extract_invoice(text, today=TODAY).invoice_number == expected


def test_two_column_header_line() -> None:
    text = (
        "Acme Example Widgets LLC            INVOICE\n"
        "Invoice Date: 2026-11-02            Due Date: 2026-12-02\n"
        "Invoice No: 9001                    Customer: Example Corp\n"
    )
    invoice = extract_invoice(text, today=TODAY)
    assert invoice.vendor == "Acme Example Widgets LLC"
    assert (invoice.invoice_date, invoice.due_date) == (date(2026, 11, 2), date(2026, 12, 2))
    assert invoice.invoice_number == "9001"


def test_total_prefers_grand_total_over_balance_due() -> None:
    text = "Subtotal 100.00\nTax 10.00\nBalance Due 60.00\nGrand Total 110.00\n"
    invoice = extract_invoice(text, today=TODAY)
    assert invoice.total == Decimal("110.00")
    assert invoice.tax_rate is None


def test_tax_registration_lines_are_ignored() -> None:
    text = "Tax ID: 12-3456789\nGST Reg No 200012345\nTotal 50.00\n"
    invoice = extract_invoice(text, today=TODAY)
    assert invoice.tax is None
    assert invoice.total == Decimal("50.00")


def test_unparseable_table_row_is_reported() -> None:
    text = (
        "Example Vendor Ltd\nInvoice No: 1\nDate: 2026-12-01\n"
        "Description   Qty   Unit Price   Amount\n"
        "Widget          2        5.00     10.00\n"
        "(continued on next page)\n"
        "Total 10.00 USD\n"
    )
    invoice = extract_invoice(text, today=TODAY)
    assert len(invoice.line_items) == 1
    assert "could not parse item row: '(continued on next page)'" in invoice.warnings


def test_empty_document_reports_everything_missing() -> None:
    invoice = extract_invoice("", today=TODAY)
    assert invoice.to_dict()["total"] is None
    assert invoice.warnings == [
        "invoice number not found",
        "invoice date not found",
        "vendor not found",
        "currency not found",
        "total not found",
        "no line items found",
    ]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Invoice Number:\nINV-55\n", "INV-55"),
        ("INVOICE\n#7781\n", "7781"),
        ("Invoice Number   Invoice Date\nINV-55           2026-12-01\n", "INV-55"),
        ("INVOICE\n14 Harbour Lane\n", None),
        ("INVOICE\n2026-12-01\n", None),
    ],
)
def test_invoice_number_on_the_next_line(text: str, expected: str | None) -> None:
    assert extract_invoice(text, today=TODAY).invoice_number == expected


def test_dates_below_their_labels() -> None:
    text = "Invoice Number   Invoice Date   Due Date\nINV-55           2026-12-01     2026-12-31\n"
    invoice = extract_invoice(text, today=TODAY)
    assert (invoice.invoice_date, invoice.due_date) == (date(2026, 12, 1), date(2026, 12, 31))


def test_other_dates_are_not_the_invoice_date() -> None:
    text = "Order Date: 2026-11-01\nDelivery date: 2026-11-20\n"
    assert extract_invoice(text, today=TODAY).invoice_date is None
    assert extract_invoice(text + "Date: 2026-12-01\n", today=TODAY).invoice_date == date(2026, 12, 1)


@pytest.mark.parametrize(
    ("lines", "expected"),
    [
        ("Total items: 3\nTotal 115.00", "115.00"),
        ("Total paid 15.00\nTotal 115.00\nBalance due 100.00", "115.00"),
        ("Total 115.00 EUR (3 items)", "115.00"),
        ("Total due 115.00 EUR by 15/01/2027", "115.00"),
        ("Balance due 60.00\nTotal due 115.00", "115.00"),
        ("Subtotal 105.00\nTotal tax 10.00\nTotal 115.00", "115.00"),
        ("Subtotal 125.00\nTotal discount 10.00\nTotal 115.00", "115.00"),
    ],
)
def test_which_line_is_the_total(lines: str, expected: str) -> None:
    assert extract_invoice(lines, today=TODAY).total == Decimal(expected)


def test_total_before_tax_is_the_subtotal() -> None:
    invoice = extract_invoice("Total excl. VAT 100.00\nVAT 20% 20.00\nTotal incl. VAT 120.00\n", today=TODAY)
    assert (invoice.subtotal, invoice.tax, invoice.total) == (
        Decimal("100.00"),
        Decimal("20.00"),
        Decimal("120.00"),
    )


def test_payment_terms_and_delivery_details_are_not_amounts() -> None:
    text = "Net 30 days\nDelivery date: 2026-11-20\nDelivery address: 14 Harbour Lane\nSubtotal 100.00\nTotal 100.00\n"
    invoice = extract_invoice(text, today=TODAY)
    assert (invoice.subtotal, invoice.shipping) == (Decimal("100.00"), None)


def test_title_line_is_not_the_vendor() -> None:
    assert extract_invoice("INVOICE #55\nAcme Ltd\n", today=TODAY).vendor == "Acme Ltd"
    assert extract_invoice("CREDIT NOTE\nAcme Ltd\n", today=TODAY).vendor == "Acme Ltd"
    assert extract_invoice("Invoice Masters Ltd\n", today=TODAY).vendor == "Invoice Masters Ltd"


def test_customer_number_and_second_column_are_not_the_customer() -> None:
    text = "Customer No: 4711\nBill To:                 Ship To:\nExample Corp             Other Corp\n"
    assert extract_invoice(text, today=TODAY).customer == "Example Corp"


@pytest.mark.parametrize("newline", ["\n", "\r\n", "\r"])
def test_bom_and_newline_styles(newline: str) -> None:
    text = "\ufeff" + newline.join(["Acme Ltd", "Invoice No: 1", "Total 5.00 EUR"])
    invoice = extract_invoice(text, today=TODAY)
    assert (invoice.vendor, invoice.invoice_number, invoice.total) == ("Acme Ltd", "1", Decimal("5.00"))
