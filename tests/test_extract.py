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


@pytest.mark.parametrize(
    ("text", "vendor", "customer"),
    [
        ("From:            Bill To:\nAcme Ltd         Example Corp\n1 Road           2 Road", "Acme Ltd", "Example Corp"),
        ("From:\tTo:\nAcme Ltd\tExample Corp", "Acme Ltd", "Example Corp"),
        ("From:   Acme Ltd      To:   Example Corp", "Acme Ltd", "Example Corp"),
        ("From:\nAcme Ltd\n\nTo:\nExample Corp", "Acme Ltd", "Example Corp"),
        ("Acme Ltd\nBill To:         Invoice Number: 7\nExample Corp     Date: 2026-12-01", "Acme Ltd", "Example Corp"),
        ("Acme Ltd\nBill To        Invoice No     Date\nExample Corp   INV-5          2026-12-01", "Acme Ltd", "Example Corp"),
        ("Acme Ltd\nINVOICE          Bill To:\n                 Example Corp", "Acme Ltd", "Example Corp"),
        ("Acme Ltd\n                 Bill To:\n1 Road           Example Corp", "Acme Ltd", "Example Corp"),
        ("Acme Ltd\nFrom: 1 November 2026   To: 30 November 2026\nBill To: Example Corp", "Acme Ltd", "Example Corp"),
        ("Acme Ltd\nFrom: 1 November   To: 30 November 2026", "Acme Ltd", None),
        ("Acme Ltd\nBill To:\n\nShip To:\nOther Corp", "Acme Ltd", None),
        ("Acme Ltd\nBill To:\nAttn: Jane Doe\nExample Corp\n2 Road", "Acme Ltd", "Example Corp"),
        ("Acme Ltd\nBill To: Attn: Jane Doe\nExample Corp", "Acme Ltd", "Example Corp"),
        ("Acme Ltd\nBill To:\nAttn: Jane Doe\n2 Road", "Acme Ltd", "Jane Doe"),
        ("Acme Ltd\nBill To:\nName: Example Corp\nAddress: 2 Road", "Acme Ltd", "Example Corp"),
    ],
)
def test_a_name_is_read_in_the_column_of_its_label(text: str, vendor: str, customer: str | None) -> None:
    invoice = extract_invoice(text, today=TODAY)
    assert (invoice.vendor, invoice.customer) == (vendor, customer)


@pytest.mark.parametrize(
    ("text", "customer"),
    [
        ("Bill To:\n    Example Corp", "Example Corp"),
        ("Bill To:\n3M Company", "3M Company"),
        ("Bill To:\nClient Solutions Ltd", "Client Solutions Ltd"),
        ("Bill To: Example Corp, Attn: Jane Doe", "Example Corp, Attn: Jane Doe"),
        ("Customer: 4711", "4711"),
        ("Date   Customer   Amount\n2026-12-01   Foo   5.00", None),
    ],
)
def test_customers_that_were_read_before(text: str, customer: str | None) -> None:
    assert extract_invoice("Acme Ltd\n" + text, today=TODAY).customer == customer


@pytest.mark.parametrize(
    "title",
    ["INVOICE INV-2041", "INVOICE INV-2041 (COPY)", "TAX INVOICE (ORIGINAL FOR RECIPIENT)", "INVOICE - ORIGINAL",
     "INVOICE COPY", "TAX INVOICE / BILL OF SUPPLY", "VAT INVOICE", "CREDIT NOTE CN-7", "CREDIT NOTE (ORIGINAL)"],
)  # fmt: skip
def test_a_title_with_an_addition_is_not_the_vendor(title: str) -> None:
    assert extract_invoice(f"{title}\nAcme Ltd\n", today=TODAY).vendor == "Acme Ltd"


@pytest.mark.parametrize(
    "name",
    ["Invoice Masters Ltd", "Tax Invoice Solutions Pvt Ltd", "Invoice (Pty) Ltd", "Invoice - Masters Ltd",
     "Credit Note Factoring Ltd"],
)  # fmt: skip
def test_a_company_named_after_invoices_is_the_vendor(name: str) -> None:
    assert extract_invoice(f"{name}\n1 Road\n", today=TODAY).vendor == name


@pytest.mark.parametrize(
    ("lines", "expected"),
    [
        ("Original Invoice Date: 2026-10-05\nCredit Note Date: 2026-12-18", date(2026, 12, 18)),
        ("Original Invoice Date: 2026-10-05\nDate: 2026-12-18", date(2026, 12, 18)),
        ("Invoice Date: 2026-10-05\nDate: 2026-12-18", date(2026, 12, 18)),
        ("Against Invoice No: 7 dated 2026-10-05\nDate: 2026-12-18", date(2026, 12, 18)),
        ("Ref: INV-7 dated 2026-10-05\nDated: 2026-12-18", date(2026, 12, 18)),
        ("Original Invoice Date   Credit Note Date\n2026-10-05              2026-12-18", date(2026, 12, 18)),
        ("Credit Note No: CN-1 dated 2026-12-18", date(2026, 12, 18)),
        ("Invoice Date: 2026-12-18", date(2026, 12, 18)),
        ("Original Invoice Date: 2026-10-05", None),
    ],
)
def test_the_date_of_a_credit_note_is_its_own(lines: str, expected: date | None) -> None:
    invoice = extract_invoice(f"Acme Ltd\nCREDIT NOTE\n{lines}\n", today=TODAY)
    assert invoice.document_type == "credit_note"
    assert invoice.invoice_date == expected
    assert ("invoice date not found" in invoice.warnings) is (expected is None)


@pytest.mark.parametrize(
    ("title", "document_type"),
    [
        ("CREDIT NOTE (ORIGINAL FOR RECIPIENT)", "credit_note"),
        ("CREDIT NOTE - COPY", "credit_note"),
        ("Credit note (CN-9) applied", "invoice"),
        ("Credit note - applied last month", "invoice"),
    ],
)
def test_a_credit_note_title_with_an_addition(title: str, document_type: str) -> None:
    assert extract_invoice(f"Acme Ltd\n{title}\n", today=TODAY).document_type == document_type


@pytest.mark.parametrize(
    ("text", "warning"),
    [
        (": 15 Januar 2027", 'due_date could not be read: "15 Januar 2027" is not a date in a known format'),
        (":   31/02/2027   Ref: 5", 'due_date could not be read: "31/02/2027" is not a date in a known format'),
        (": Net 30", 'due_date is not a date but payment terms: "Net 30"'),
        (": within 14 days", 'due_date is not a date but payment terms: "within 14 days"'),
        ("   Currency\nNet 30     EUR", 'due_date is not a date but payment terms: "Net 30"'),
        (": on receipt", None),
        (":\n14 Harbour Lane", None),
        ("   Order 12\nsoon       5", None),
        (": 2027-01-15", None),
    ],
)
def test_a_due_date_that_cannot_be_read_is_reported(text: str, warning: str | None) -> None:
    invoice = extract_invoice(f"Acme Ltd\nDate: 2026-12-01\nDue Date{text}\nTotal due: 120.00\n", today=TODAY)
    assert [w for w in invoice.warnings if w.startswith("due_date")] == ([warning] if warning else [])


def test_an_unreadable_invoice_date_is_reported_when_another_date_is_used() -> None:
    invoice = extract_invoice("Invoice Date: 1 Dezember 2026\nDate: 2026-11-30\n", today=TODAY)
    assert invoice.invoice_date == date(2026, 11, 30)
    assert 'invoice_date could not be read: "1 Dezember 2026" is not a date in a known format' in invoice.warnings


@pytest.mark.parametrize("label", ["Completion date", "Check-in date", "Installation Date", "Renewal date"])
def test_dates_of_the_work_are_not_the_invoice_date(label: str) -> None:
    assert extract_invoice(f"{label}: 2026-11-20\n", today=TODAY).invoice_date is None
    text = f"{label}: 2026-11-20\nDate: 2026-12-01\n"
    assert extract_invoice(text, today=TODAY).invoice_date == date(2026, 12, 1)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Invoice No: 2026 0042", "2026 0042"),
        ("Invoice No: 12 345 678   Date: 2026-12-01", "12 345 678"),
        ("Invoice No: 1001 Page 1", "1001"),
        ("Invoice No: 1001 2026-12-01", "1001"),
        ("Invoice No: 1001 15 January 2027", "1001"),
    ],
)
def test_an_invoice_number_printed_in_groups(text: str, expected: str) -> None:
    assert extract_invoice(text, today=TODAY).invoice_number == expected


@pytest.mark.parametrize("word", ["Customer", "Client", "Buyer"])
@pytest.mark.parametrize(
    "label",
    ["{} Name: ", "{} Name:\n", "{} Name\n", "{} Name   ", "{} Details\n", "{} Details: ", "{} Address\n", "{} (Bill to)\n"],
)
def test_a_longer_customer_label_is_not_part_of_the_name(word: str, label: str) -> None:
    text = f"Acme Ltd\nInvoice No: 1\n{label.format(word)}Dock Nine Ltd\n9 Dock Road\n"
    assert extract_invoice(text, today=TODAY).customer == "Dock Nine Ltd"


@pytest.mark.parametrize(
    "label",
    [
        "BILL TO / SHIP TO\n",
        "Bill To / Ship To: ",
        "Ship To / Bill To:\n",
        "Sold To / Bill To\n",
        "Billed To (Customer)\n",
        "Bill To Party\n",
        "Bill To Name: ",
        "Bill To Address:\n",
        "Customer and delivery address\n",
        "Customer Address: 9 Dock Road\nCustomer Name: ",
        # These were right before.
        "Bill To: ",
        "Bill To ",
        "Customer No: 5\nCustomer: ",
    ],
)
def test_labels_of_the_party_that_pays(label: str) -> None:
    text = f"Acme Ltd\nInvoice No: 1\n{label}Dock Nine Ltd\n9 Dock Road\n"
    assert extract_invoice(text, today=TODAY).customer == "Dock Nine Ltd"


@pytest.mark.parametrize("label", ["Bill To: ", "Bill To:\n", "Bill To ", "Customer: ", "Buyer:\n"])
@pytest.mark.parametrize("name", ["Customer Details Ltd", "Name Badge Co", "Address Systems Ltd", "The Page Company"])
def test_companies_named_like_a_label(label: str, name: str) -> None:
    text = f"Acme Ltd\nInvoice No: 1\n{label}{name}\n9 Dock Road\n"
    assert extract_invoice(text, today=TODAY).customer == name


@pytest.mark.parametrize("field", ["Invoice Date: 1 December 2026", "Invoice No: 7", "PO #: 88", "Ship To: Depot"])
def test_a_name_ends_where_a_field_begins(field: str) -> None:
    for label in ("Bill To: ", "Bill To:\n"):
        text = f"Acme Ltd\n{label}Harbour Ltd {field}\n"
        assert extract_invoice(text, today=TODAY).customer == "Harbour Ltd"


@pytest.mark.parametrize("name", ["Invoice Date Systems Ltd", "Order Number One Ltd"])
def test_a_company_that_starts_like_a_field(name: str) -> None:
    invoice = extract_invoice(f"{name}\nInvoice No: 1\nBill To: {name}\n", today=TODAY)
    assert (invoice.vendor, invoice.customer) == (name, name)


@pytest.mark.parametrize(
    "lines",
    [
        "Your order 77 dated 5 October 2026",
        "PO No: 88      Date: 5 October 2026",
        "PO No:   88   Date:   5 October 2026",
        "Quotation Q-17 dated 5 October 2026",
        "Delivery Note DN-5      Date: 5 October 2026",
        "Contract C-9 dated 5 October 2026",
        "Original Invoice INV-0 dated 5 October 2026",
        "Original Invoice Date: 5 October 2026",
    ],
)
def test_the_date_of_another_document_is_not_the_invoice_date(lines: str) -> None:
    head = f"Acme Ltd\nInvoice No: 1\n{lines}\n"
    assert extract_invoice(head + "Date: 1 December 2026\n", today=TODAY).invoice_date == date(2026, 12, 1)
    if "   Date:" in lines:
        return  # a plain "Date:" beside the number counts when it is the only one
    invoice = extract_invoice(head, today=TODAY)
    assert invoice.invoice_date is None
    assert "invoice date not found" in invoice.warnings


@pytest.mark.parametrize(
    "line",
    [
        # The only date there is: a row of the header, not the date of the order.
        "Invoice No: INV-1\nPO No: 88      Date: 1 December 2026",
        "Invoice No: INV-1\nYour Order: 88      Date: 1 December 2026\nDue Date: 31 December 2026",
        "Invoice No: INV-1      PO No: 88      Date: 1 December 2026",
        "Invoice INV-1 dated 1 December 2026",
        "PO No: 88      Invoice Date: 1 December 2026",
        "Mail Order House, 12 High Street      Date: 1 December 2026",
        "P.O. Box 12      Date: 1 December 2026",
        "PO No: 88\nDate: 1 December 2026",
        "Invoice No      PO No      Date\nINV-1      88      1 December 2026",
    ],
)
def test_the_date_of_the_invoice_beside_an_order(line: str) -> None:
    assert extract_invoice(f"Acme Ltd\n{line}\n", today=TODAY).invoice_date == date(2026, 12, 1)


def test_the_date_beside_the_invoice_a_credit_note_corrects() -> None:
    text = (
        "CREDIT NOTE\nAcme Ltd\nCredit Note No: CN-3\n"
        "Against Invoice: NR-1      Date: 5 October 2026\nDate: 1 December 2026\n"
    )
    assert extract_invoice(text, today=TODAY).invoice_date == date(2026, 12, 1)


@pytest.mark.parametrize(
    ("lines", "expected"),
    [
        ("Number: CN-3\nOriginal Invoice No: NR-1", "CN-3"),
        ("Credit Note Ref: CN-3\nOriginal Invoice No: NR-1", "CN-3"),
        ("Document No: CN-3\nInvoice No: NR-1", "CN-3"),
        ("Original Invoice No: NR-1", None),
        ("Against Invoice: NR-1", None),
        ("Reference to Invoice No: NR-1", None),
        # These were right before.
        ("Credit Note No: CN-3\nOriginal Invoice No: NR-1", "CN-3"),
        ("Invoice No: CN-3", "CN-3"),
        ("Our Ref: ABC      Invoice No: CN-3", "CN-3"),
    ],
)
def test_the_number_of_a_credit_note_is_its_own(lines: str, expected: str | None) -> None:
    invoice = extract_invoice(f"CREDIT NOTE\nAcme Ltd\n{lines}\n", today=TODAY)
    assert invoice.invoice_number == expected
    assert ("invoice number not found" in invoice.warnings) == (expected is None)


@pytest.mark.parametrize(
    "title",
    ["FINAL INVOICE", "RETAIL INVOICE", "INVOICE FOR SERVICES", "Invoice for December 2026", "INVOICE SUMMARY"]
    + ["CUSTOMER COPY", "Page 1 / 2"],
)
def test_more_titles_are_not_the_vendor(title: str) -> None:
    invoice = extract_invoice(f"{title}\nAcme Ltd\nInvoice No: 1\n", today=TODAY)
    assert (invoice.vendor, invoice.customer) == ("Acme Ltd", None)


@pytest.mark.parametrize(
    "lines",
    ["Invoice Date      Due Date\n1 December 2026      31 December 2026", "Bill To\nHarbour Ltd", "Customer Details\nHarbour Ltd"],
)
def test_a_label_is_not_the_vendor(lines: str) -> None:
    invoice = extract_invoice(f"INVOICE\n{lines}\n", today=TODAY)
    assert invoice.vendor is None
    assert "vendor not found" in invoice.warnings


@pytest.mark.parametrize("name", ["Final Invoice Services Ltd", "Invoice for Growth Ltd", "Name Badge Co", "Page One Books"])
def test_companies_named_like_a_title_are_the_vendor(name: str) -> None:
    assert extract_invoice(f"{name}\nInvoice No: 1\n", today=TODAY).vendor == name


# --- labels, titles and columns -------------------------------------------------------

TABLE = """
Description              Qty   Unit price   Amount
Garden work                4       $25.00  $100.00

Subtotal                                   $100.00
Total                                      $100.00
"""
NUMBER_AND_DATE = "Invoice No: INV-7\nInvoice Date: 1 December 2026\n"
#: Names that begin or end like a label, a title or a date.
NAMES = [
    "Final Invoice Services Ltd", "Contract Cleaning Ltd", "Date Palm Trading Ltd", "From Scratch Bakery Ltd",
    "Bank Street Books", "The Page Company", "Seller Group", "To The Moon Ltd", "Date Night",
    "Phone House", "Reference Point", "Due Diligence Ltd", "Credit Note Bureau Ltd", "Project 7 Brewing",
    "Studio 54", "3M Company", "May Trading", "Site Services",
]  # fmt: skip


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize(
    "header",
    [
        "{name}\n12 High Street\n" + NUMBER_AND_DATE,
        "INVOICE\n{name}\n12 High Street\n" + NUMBER_AND_DATE,
        "INVOICE                 {name}\n                        12 High Street\n" + NUMBER_AND_DATE,
        "INVOICE\nFrom\n{name}\n12 High Street\n" + NUMBER_AND_DATE,
        "INVOICE\nFrom: {name}\n" + NUMBER_AND_DATE,
        "INVOICE\nDate of issue 1 December 2026\n{name}\nInvoice No: INV-7\n",
        "{name} Invoice Date: 1 December 2026\nInvoice No: INV-7\n",
        "{name} Tel: 0117 496 0000\n" + NUMBER_AND_DATE,
    ],
    ids=["first", "below title", "beside title", "from", "from:", "below a date", "before a date", "before a phone"],
)
def test_a_vendor_named_like_a_label(name: str, header: str) -> None:
    invoice = extract_invoice(header.format(name=name) + "Bill To: Harbour Ltd\n" + TABLE, today=TODAY)
    assert (invoice.vendor, invoice.customer) == (name, "Harbour Ltd")
    assert (invoice.document_type, invoice.invoice_number) == ("invoice", "INV-7")
    assert invoice.invoice_date == date(2026, 12, 1)


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize(
    "block",
    [
        "Bill To: {name}\n12 High Street",
        "Bill To\n{name}\n12 High Street",
        "Bill To      {name}\n             12 High Street",
        "Bill To                  Oak Gardens Ltd\n{name}               5 Hill Lane\n12 High Street     Leeds",
        "To\n{name}\n12 High Street",
        "Customer     {name}\nProject      Roof",
        "Bill To: {name} Invoice Date: 1 December 2026\n12 High Street",
        "Bill To: {name} Tel: 0117 496 0000\n12 High Street",
    ],
    ids=["same line", "below", "beside", "below, vendor beside", "to", "list", "before a date", "before a phone"],
)
def test_a_customer_named_like_a_label(name: str, block: str) -> None:
    text = f"Oak Gardens Ltd\n{NUMBER_AND_DATE}{block.format(name=name)}\n{TABLE}"
    invoice = extract_invoice(text, today=TODAY)
    assert (invoice.vendor, invoice.customer) == ("Oak Gardens Ltd", name)


@pytest.mark.parametrize(
    "field",
    [
        "Contract Ref: C-12", "Project Ref: P-9", "Job Order: 12", "Company VAT No: GB123456789", "Order Date: 3 October 2026",
        "Bank account: 12345678", "Head Office Tel: 0117 496 0000", "Mode of payment: Transfer", "Vehicle Registration Date: 2026",
    ],
)  # fmt: skip
def test_the_first_words_of_a_label_are_not_a_name(field: str) -> None:
    # As the vendor there is none; below "Bill To" the next line has the name.
    vendor = extract_invoice(f"INVOICE\n{field}\n{NUMBER_AND_DATE}", today=TODAY)
    customer = extract_invoice(f"Acme Ltd\n{NUMBER_AND_DATE}Bill To:\n{field}\nHarbour Ltd\n", today=TODAY)
    assert vendor.vendor is None
    assert "vendor not found" in vendor.warnings
    assert customer.customer == "Harbour Ltd"


def test_words_of_a_label_after_a_name_are_cut_too() -> None:
    text = f"Acme Ltd\n{NUMBER_AND_DATE}Bill To: Harbour Ltd Customer VAT No: GB123456789\n"
    assert extract_invoice(text, today=TODAY).customer == "Harbour Ltd"


@pytest.mark.parametrize(
    "label",
    ["Date of issue: 1 December 2026", "Date of issue December 1, 2026", "Issued on 1 December 2026", "Due 31 December 2026",
     "Due Date 31 December 2026", "Date due December 31, 2026", "Date of Invoice: 1 December 2026"],
)  # fmt: skip
def test_the_vendor_below_a_date_of_the_document(label: str) -> None:
    text = f"INVOICE\n{label}\nInvoice number INV-7\n\nAcme Ltd\n\nBill to\nHarbour Ltd\n{TABLE}"
    invoice = extract_invoice(text, today=TODAY)
    assert (invoice.vendor, invoice.customer) == ("Acme Ltd", "Harbour Ltd")


@pytest.mark.parametrize(
    "line", ["Payment terms 30 days", "Due on receipt", "$100.00 due 31 December 2026", "www.example.com"]
)
def test_a_field_without_a_colon_is_not_the_vendor(line: str) -> None:
    invoice = extract_invoice(f"INVOICE\n{line}\n{NUMBER_AND_DATE}Bill To: Harbour Ltd\n{TABLE}", today=TODAY)
    assert invoice.vendor is None


@pytest.mark.parametrize(
    "beside",
    ["PAID", "Page 1 of 2", "No. 5", "INV-7", "www.example.com", "1 December 2026", "Thank you for your business"],
)
def test_what_stands_beside_the_title_can_be_something_else(beside: str) -> None:
    text = f"INVOICE              {beside}\nAcme Ltd\n{NUMBER_AND_DATE}"
    assert extract_invoice(text, today=TODAY).vendor == "Acme Ltd"


def test_an_address_beside_the_title_is_not_the_vendor() -> None:
    address = "INVOICE                 12 High Street\n                        Greater Bristol\n"
    assert extract_invoice(address + NUMBER_AND_DATE, today=TODAY).vendor is None
    assert extract_invoice(address + "Acme Ltd\n" + NUMBER_AND_DATE, today=TODAY).vendor == "Acme Ltd"


@pytest.mark.parametrize(
    "vendor, customer", [("From", "To"), ("Seller", "Buyer"), ("Supplier", "Customer"), ("FROM", "BILL TO")]
)
def test_party_labels_without_a_colon(vendor: str, customer: str) -> None:
    below = f"INVOICE\n{vendor}\nAcme Ltd\n\n{customer}\nHarbour Ltd\n\n{NUMBER_AND_DATE}{TABLE}"
    columns = f"INVOICE\n{vendor:<20}{customer}\n{'Acme Ltd':<20}Harbour Ltd\n{NUMBER_AND_DATE}{TABLE}"
    for text in (below, columns):
        invoice = extract_invoice(text, today=TODAY)
        assert (invoice.vendor, invoice.customer) == ("Acme Ltd", "Harbour Ltd")


def test_a_code_below_a_customer_heading_is_not_a_name() -> None:
    text = f"Acme Ltd\n{NUMBER_AND_DATE}Order          Customer\n77             C-100\n{TABLE}"
    assert extract_invoice(text, today=TODAY).customer is None


def test_from_and_to_in_a_table_are_not_the_parties() -> None:
    text = f"INVOICE\n{NUMBER_AND_DATE}\nFrom      To       Nights\nLondon    Paris    3\n{TABLE}"
    invoice = extract_invoice(text, today=TODAY)
    assert (invoice.vendor, invoice.customer) == (None, None)


@pytest.mark.parametrize(
    "beside", ["Tel 0117 496 0000", "12 High Street", "Acme Ltd", "info@example.com", "Remittance Centre"]
)
@pytest.mark.parametrize("name", ["Harbour Ltd", "Jane Roe"])
def test_the_name_below_bill_to_wins_over_the_next_column(beside: str, name: str) -> None:
    text = f"Acme Ltd\n{NUMBER_AND_DATE}Bill To:            {beside}\n{name:<20}Leeds\n4 Quay Road\n{TABLE}"
    assert extract_invoice(text, today=TODAY).customer == name


@pytest.mark.parametrize(
    "below", ["Sales Rep     Jane Roe", "Terms         Net 30", "Vessel        Mary Ann", "12 High Street"]
)
def test_the_name_beside_bill_to_when_no_name_is_below(below: str) -> None:
    text = f"Acme Ltd\n{NUMBER_AND_DATE}Bill To       Harbour Ltd\n{below}\n{TABLE}"
    assert extract_invoice(text, today=TODAY).customer == "Harbour Ltd"


@pytest.mark.parametrize("word", ["Customer", "Client", "Buyer"])
@pytest.mark.parametrize(
    "label", ["Mobile: 0790 123456", "TRN: 100234567800003", "Manager: Jane Roe", "Manager     Jane Roe"]
)
def test_another_label_that_begins_with_customer(word: str, label: str) -> None:
    text = f"Acme Ltd\n{NUMBER_AND_DATE}{word} {label}\nBill To: Harbour Ltd\n{TABLE}"
    assert extract_invoice(text, today=TODAY).customer == "Harbour Ltd"


@pytest.mark.parametrize(
    ("lines", "expected"),
    [
        ("Invoice Number     45 Market Road\nINV-7              Leeds", "INV-7"),
        ("Invoice Number     12A Market Road\nINV-7              Leeds", "INV-7"),
        ("Invoice Number     45 Market Road", None),
        ("Invoice Number     45\nDate               1 December 2026", "45"),
        ("Invoice No.     2027-0042 Rev B", "2027-0042"),
        ("Invoice No     1001      Date     1 December 2026", "1001"),
    ],
)
def test_an_address_beside_the_label_of_the_number(lines: str, expected: str | None) -> None:
    invoice = extract_invoice(f"Acme Ltd\n{lines}\nBill To: Harbour Ltd\n{TABLE}", today=TODAY)
    assert (invoice.vendor, invoice.invoice_number) == ("Acme Ltd", expected)


def test_a_number_below_its_label_is_not_the_vendor() -> None:
    text = f"INVOICE\nInvoice Number\nINV-7\nAcme Ltd\nInvoice Date: 1 December 2026\n{TABLE}"
    invoice = extract_invoice(text, today=TODAY)
    assert (invoice.vendor, invoice.invoice_number) == ("Acme Ltd", "INV-7")


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("Invoice No: RE-2027 0042", "RE-2027 0042"),
        ("Invoice No: 2027 / 42", "2027 / 42"),
        ("Invoice No: 42 / 2027     Page 1", "42 / 2027"),
        ("PO / Invoice No: 88 / 2027", "88"),
        ("Invoice No: INV-7 2027", "INV-7"),
        ("Invoice No: 7 / 88", "7"),
    ],
)
def test_an_invoice_number_with_a_year_and_a_space(line: str, expected: str) -> None:
    assert extract_invoice(f"Acme Ltd\n{line}\n", today=TODAY).invoice_number == expected


@pytest.mark.parametrize(
    ("lines", "expected"),
    [
        ("Pro-forma Invoice No: PF-4\nInvoice No: INV-7", "INV-7"),
        ("Original Invoice No: INV-1\nINVOICE INV-7", "INV-7"),
        ("Pro-forma Invoice No: PF-4", "PF-4"),
        ("PROFORMA INVOICE\nProforma Invoice No: PF-4\nInvoice 2026", "PF-4"),
    ],
)
def test_the_number_of_a_proforma_comes_last(lines: str, expected: str) -> None:
    assert extract_invoice(f"Acme Ltd\n{lines}\n", today=TODAY).invoice_number == expected


@pytest.mark.parametrize(
    "label",
    ["Credit No: CN-3", "Memo No: CN-3", "CN No: CN-3", "CN # CN-3", "Number CN-3", "Number     CN-3", "No: CN-3"],
)
def test_short_labels_for_the_number_of_a_credit_note(label: str) -> None:
    invoice = extract_invoice(f"CREDIT NOTE\nAcme Ltd\n{label}\nInvoice No: INV-1\n", today=TODAY)
    assert invoice.invoice_number == "CN-3"


@pytest.mark.parametrize("line", ["No 12 High Street", "Credit Limit: 500"])
def test_other_lines_are_not_the_number_of_a_credit_note(line: str) -> None:
    invoice = extract_invoice(f"CREDIT NOTE\nAcme Ltd\n{line}\nInvoice No: INV-1\n", today=TODAY)
    assert invoice.invoice_number == "INV-1"


@pytest.mark.parametrize(
    "label",
    ["Job Date", "Pickup Date", "Finish Date", "Registration date", "Last visit date", "Policy Date", "Updated date"],
)
def test_any_other_word_before_date_names_another_date(label: str) -> None:
    other = f"Acme Ltd\nInvoice No: 1\n{label}: 5 October 2026\n"
    assert extract_invoice(other + "Date: 1 December 2026\n", today=TODAY).invoice_date == date(2026, 12, 1)
    alone = extract_invoice(other, today=TODAY)
    assert alone.invoice_date is None
    assert "invoice date not found" in alone.warnings


@pytest.mark.parametrize(
    "label",
    ["Tax Date", "Bill Date", "Document date", "Place and Date", "Transaction Date", "Invoice No. & Date", "No 5 Date",
     "Harbour Ltd Date", "Oak Gardens Date"],
)  # fmt: skip
def test_words_before_the_date_of_the_document(label: str) -> None:
    text = f"Acme Ltd\nInvoice No: 1\n{label}: 1 December 2026\n"
    assert extract_invoice(text, today=TODAY).invoice_date == date(2026, 12, 1)


def test_many_date_labels_in_a_line_do_not_slow_the_reading_down() -> None:
    from invoice_extractor.extract import _PLAIN_DATE, MAX_LABELS, _labels

    calls = []

    class Counting(str):
        """A line that counts how often a part of it is taken."""

        def __getitem__(self, key):  # type: ignore[no-untyped-def]
            calls.append(key)
            return super().__getitem__(key)

    assert len(list(_labels(Counting("date " * 199), _PLAIN_DATE, False))) <= MAX_LABELS
    assert len(calls) <= 5 * MAX_LABELS
