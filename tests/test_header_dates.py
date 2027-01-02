"""Which date of the header is the invoice date, and which the due date."""

from __future__ import annotations

from datetime import date

import pytest

from invoice_extractor import extract_invoice
from invoice_extractor.models import Invoice

from .conftest import TODAY

OWN = date(2026, 12, 3)
DUE = date(2027, 1, 2)


def extract(lines: str) -> Invoice:
    return extract_invoice(f"Acme Ltd\nInvoice No: 88231\n{lines}\nCustomer: Harbour Ltd\n", today=TODAY)


@pytest.mark.parametrize(
    "label",
    ["Statement Date", "Transaction Date", "Receipt Date", "Sales Date", "Current Date", "Posting Date", "Ship-by Date",
     "Last Invoice Date", "PO Issue Date", "PO issued", "E-way Bill Date", "Shipping Bill Date", "Bill of Lading Date",
     "Delivery Challan No: 5 Date", "Previous Statement Date", "Payment Receipt Date"],
)  # fmt: skip
def test_the_exact_label_comes_before_another_date(label: str) -> None:
    assert extract(f"{label}: 2026-10-05\nDate: 2026-12-03").invoice_date == OWN


@pytest.mark.parametrize(
    "label",
    ["Last Invoice Date", "Parent Invoice Date", "Next Invoice Date", "First invoice date", "PO Issue Date", "Policy Issue Date",
     "Card Issue Date", "Permit issued", "License issued on", "Report Issued", "Cheque issued on", "Passport Date of Issue",
     "Purchase Order Date Issued", "Crane issued", "Permit 77 issued"],
)  # fmt: skip
def test_the_date_of_another_paper_is_never_the_invoice_date(label: str) -> None:
    assert extract(f"{label}: 2026-10-05\nInvoice Date: 2026-12-03").invoice_date == OWN
    alone = extract(f"{label}: 2026-10-05")
    assert alone.invoice_date is None
    assert "invoice date not found" in alone.warnings


def test_a_row_of_date_labels() -> None:
    invoice = extract("Statement Date       Date               Due\n2026-10-05           2026-12-03         2027-01-02")
    assert (invoice.invoice_date, invoice.due_date) == (OWN, DUE)


@pytest.mark.parametrize(
    "line",
    [
        "Statement Date: 2026-12-03",
        "Sales Date: 2026-12-03",
        "This invoice was issued on 2026-12-03",
        "Harbour Ltd Issue Date: 2026-12-03",
        "Tax Invoice Date: 2026-12-03",
        "12 High Street Invoice Date 2026-12-03",
        "Issued by Jane Roe on 2026-10-01\nInvoice Date: 2026-12-03",
    ],
)
def test_dates_that_still_count(line: str) -> None:
    assert extract(line).invoice_date == OWN


def test_a_date_column_of_the_item_table_is_not_an_exact_label() -> None:
    text = (
        "Acme Ltd\nInvoice No: 88231\nStatement Date: 2026-12-03\n\n"
        "Date         Description        Hours   Rate    Amount\n2026-11-01   Site visit          4      50.00   200.00\n"
    )
    assert extract_invoice(text, today=TODAY).invoice_date == OWN


@pytest.mark.parametrize("label", ["Due Date:", "Payment due:", "Due:", "Date due:"])
@pytest.mark.parametrize(
    "other",
    ["Previous balance due 2026-10-05", "Deposit due 2026-12-10", "Return due: 2026-12-10", "Next service due: 2027-03-05",
     "Renewal due 2027-03-05", "Delivery due: 2026-12-10", "First instalment due 2026-12-10",
     "Discount due by 2026-12-10"],
)  # fmt: skip
def test_something_else_that_is_due(other: str, label: str) -> None:
    assert extract(f"Date: 2026-12-03\n{other}\n{label} 2027-01-02").due_date == DUE
    assert extract(f"Date: 2026-12-03\n{other}").due_date is None


@pytest.mark.parametrize(
    "line",
    ["Amount due 2027-01-02: $20.00", "Balance due by 2027-01-02", "Payment is due by 2027-01-02", "Rent due 2027-01-02",
     "Harbour Ltd Due Date: 2027-01-02", "Invoice due 2027-01-02"],
)  # fmt: skip
def test_due_dates_that_still_count(line: str) -> None:
    assert extract(f"Date: 2026-12-03\n{line}").due_date == DUE
