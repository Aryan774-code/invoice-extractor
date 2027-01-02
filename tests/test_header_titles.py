"""Titles, stamps and headings above the items: the type of the document and the names of the parties."""

from __future__ import annotations

from pathlib import Path

import pytest

from invoice_extractor import extract_invoice
from invoice_extractor.models import Invoice

from .conftest import TODAY, build_pdf

TABLE = "\nDescription        Qty   Unit Price   Amount\nDoor               1     $20.00       $20.00\nTotal                                 $20.00\n"
NUMBER = "Invoice No: 88231       Date: 2026-12-03\n"


def extract(header: str) -> Invoice:
    return extract_invoice(f"{header}\n{TABLE}", today=TODAY)


# --- the title of a credit note in another column ---------------------------------------


@pytest.mark.parametrize(
    "header",
    [
        "Acme Ltd                          CREDIT NOTE\n12 High St              Credit Note No: CN-9\nInvoice No: 88231",
        "Acme Ltd                          CREDIT NOTE\n12 High St              No: CN-9\nInvoice No: 88231",
        "Acme Ltd                          CREDIT NOTE CN-9\nInvoice No: 88231",
        "Acme Ltd          CREDIT NOTE          Page 1 of 1\nNumber: CN-9\nInvoice No: 88231",
        "Acme Ltd                          CREDIT MEMO\nCredit Memo #: CN-9\nInvoice #: 88231",
        "Acme Ltd\n12 High St              Credit Note No: CN-9\nLeeds                   Invoice No: 88231",
        "Acme Ltd\nInvoice No: 88231       CREDIT NOTE\nCredit Note No: CN-9",
    ],
)
def test_a_credit_note_with_its_title_on_the_right(header: str) -> None:
    invoice = extract(f"{header}\nDate: 2026-12-10\nCustomer: Harbour Ltd")
    assert (invoice.document_type, invoice.invoice_number) == ("credit_note", "CN-9")
    assert (invoice.vendor, invoice.customer) == ("Acme Ltd", "Harbour Ltd")
    assert invoice.warnings == []


def test_a_credit_note_with_its_title_on_the_right_in_a_pdf(tmp_path: Path) -> None:
    pytest.importorskip("pdfplumber")
    from invoice_extractor.reader import read_pdf

    path = tmp_path / "credit.pdf"
    path.write_bytes(
        build_pdf(
            ["Acme Ltd                          CREDIT NOTE", "12 High St                        Credit Note No: CN-9",
             "Invoice No: 88231                 Date: 2026-12-10"]
        )
    )  # fmt: skip
    invoice = extract_invoice(read_pdf(path), today=TODAY)
    assert (invoice.document_type, invoice.invoice_number) == ("credit_note", "CN-9")


@pytest.mark.parametrize(
    "header",
    [
        "INVOICE                 Credit Note No: CN-9\nInvoice No: 88231",
        "INVOICE\nInvoice No: 88231       Credit Note No: CN-9",
        "12 High St              Credit Note No: CN-9\nINVOICE\nInvoice No: 88231",
        "INVOICE                 Credit Note\nInvoice No: 88231",
        "Invoice No: 88231       Credit Note: none",
        "Invoice No: 88231       Less Credit Note CN-9",
        "Invoice No: 88231\nOrder No      Credit Note      Terms\n77            none             Net 30",
    ],
)
def test_a_credit_note_named_on_the_right_of_an_invoice(header: str) -> None:
    invoice = extract(f"Acme Ltd\n{header}\nDate: 2026-12-03\nCustomer: Harbour Ltd")
    assert (invoice.document_type, invoice.invoice_number) == ("invoice", "88231")
    assert invoice.warnings == []


def test_a_header_without_a_title_that_names_both_is_reported() -> None:
    invoice = extract("Acme Ltd\nInvoice No: 88231       Credit Note No: CN-9\nDate: 2026-12-03")
    assert (invoice.document_type, invoice.invoice_number) == ("invoice", "88231")
    assert invoice.warnings == [
        "document type is uncertain: the header names both an invoice and a credit note; read as an invoice"
    ]


# --- what is not the name of a company --------------------------------------------------


@pytest.mark.parametrize(
    "line",
    ["ORIGINAL FOR RECIPIENT", "(ORIGINAL FOR RECIPIENT)", "DUPLICATE FOR TRANSPORTER", "TRIPLICATE FOR SUPPLIER", "Original",
     "Original Copy", "EXTRA COPY", "PAID IN FULL", "OVERDUE", "DRAFT", "ORIGINAL          TAX INVOICE"]
    + ["BILL", "RECEIPT", "STATEMENT", "CASH INVOICE", "RETAIL / TAX INVOICE", "SALES ORDER INVOICE", "FREELANCE INVOICE",
       "HOTEL INVOICE", "e-Invoice", "Your invoice"],
)  # fmt: skip
def test_a_copy_mark_or_title_is_not_the_vendor(line: str) -> None:
    assert extract(f"{line}\nAcme Ltd\n{NUMBER}").vendor == "Acme Ltd"


def test_a_double_title_is_not_the_vendor() -> None:
    invoice = extract("INVOICE CREDIT NOTE\nAcme Ltd\nCredit Note No: CN-9")
    assert (invoice.document_type, invoice.vendor) == ("credit_note", "Acme Ltd")


@pytest.mark.parametrize("label", ["Bill From", "Billed From:", "Invoice from:", "Service provider:", "Sold By", "Sold by:"])
def test_more_labels_of_the_vendor(label: str) -> None:
    below = extract(f"INVOICE\n{NUMBER}{label}\nAcme Ltd\n12 High St\n\nBill To:\nHarbour Ltd")
    beside = extract(f"INVOICE\n{label:<30}Bill To\n{'Acme Ltd':<30}Harbour Ltd\n{NUMBER}")
    for invoice in (below, beside):
        assert (invoice.vendor, invoice.customer) == ("Acme Ltd", "Harbour Ltd")


@pytest.mark.parametrize("label", ["Remit To", "REMIT TO", "Pay To", "Payable To", "Consignor"])
def test_a_heading_gives_no_vendor_and_a_warning(label: str) -> None:
    invoice = extract(f"INVOICE\n{NUMBER}{label}\nFirst Dock Bank\n\nBill To:\nHarbour Ltd")
    assert invoice.vendor is None
    assert "vendor not found" in invoice.warnings


def test_a_salesperson_is_not_the_vendor() -> None:
    assert extract(f"Acme Ltd\nSold by: Jane Roe\n{NUMBER}").vendor == "Acme Ltd"
    invoice = extract(f"INVOICE\nSold by: Jane Roe\n{NUMBER}")
    assert invoice.vendor is None
    assert "vendor not found" in invoice.warnings


@pytest.mark.parametrize(
    "heading", ["Salesperson", "Sales Rep", "Project", "Ship Via", "Terms", "Payment Method", "Remit To", "Crane Operator"]
)
def test_the_heading_beside_customer_is_not_the_customer(heading: str) -> None:
    invoice = extract(f"INVOICE\nAcme Ltd\n{NUMBER}\n{'Customer':<30}{heading}\n{'Harbour Ltd':<30}Jane Roe")
    assert invoice.customer == "Harbour Ltd"


@pytest.mark.parametrize(
    "name",
    ["Original Ltd", "Paid Media Ltd", "Copy Shop Ltd", "Receipt Bank Ltd", "Bill Smith", "Hotel Invoice Ltd", "Carrier",
     "Cash Converters", "Project Seven Ltd", "Description Studio", "Sold By Us Ltd", "Credit Suisse", "Terms & Co"],
)  # fmt: skip
def test_names_that_begin_like_a_heading(name: str) -> None:
    assert extract(f"{name}\n{NUMBER}Bill To: Harbour Ltd").vendor == name
    assert extract(f"Acme Ltd\n{NUMBER}Bill To: {name}").customer == name
    assert extract(f"Acme Ltd\n{NUMBER}Customer\n{name}\n12 Dock Road").customer == name


def test_the_name_beside_customer_above_another_company() -> None:
    assert extract(f"INVOICE\n{NUMBER}Customer      Brightwater\nSupplier      Acme Ltd").customer == "Brightwater"
