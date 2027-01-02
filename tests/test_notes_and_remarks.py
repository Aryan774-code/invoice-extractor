"""Greetings above the vendor, and currencies that only the remarks name."""

from __future__ import annotations

import pytest

from invoice_extractor import extract_invoice
from invoice_extractor.models import Invoice

from .conftest import TODAY

REST = (
    "\nInvoice No: 88231       Date: 2026-12-03\nBill To: Harbour Ltd\n\n"
    "Description        Qty   Unit Price   Amount\nDoor               1     $20.00       $20.00\nTotal                                 $20.00\n"
)
NOTES = [
    "Thank you for your order!", "Thank you", "Thanks for shopping with us", "Thank you for choosing Acme Ltd", "Welcome!",
    "Welcome to Acme Ltd", "Hello!", "Dear Customer,", "Season's Greetings", "Happy New Year 2027", "We appreciate your business",
    "Please find your invoice below", "Here is your invoice", "Subject to Pune Jurisdiction", "SUBJECT TO PUNE JURISDICTION ONLY",
    "All disputes are subject to Delhi jurisdiction only.", "E. & O.E.", "This is a computer generated invoice", "Since 1985",
    "|| Shree Ganesh ||", "Shree Ganeshaya Namah", "Om Namah Shivaya", "!! Jai Hanuman !!", "Bismillah ir Rahman ir Rahim",
    "Praise the Lord", "\u0936\u094d\u0930\u0940 \u0917\u0923\u0947\u0936\u093e\u092f \u0928\u092e\u0903",
]  # fmt: skip


def header(lines: str) -> Invoice:
    return extract_invoice(lines + REST, today=TODAY)


@pytest.mark.parametrize("note", NOTES)
def test_a_note_above_the_name_is_not_the_vendor(note: str) -> None:
    assert header(f"{note}\nAcme Ltd").vendor == "Acme Ltd"
    assert header(f"{note}\nBrightwater\n12 High Street").vendor == "Brightwater"
    assert header(f"INVOICE{note:>50}\nAcme Ltd").vendor == "Acme Ltd"


@pytest.mark.parametrize("note", NOTES)
@pytest.mark.parametrize("below", ["", "\n12 High Street", "\nHarbour Ltd"])
def test_a_note_without_a_name_below_gives_a_warning(note: str, below: str) -> None:
    invoice = header(note + below)
    assert invoice.vendor is None
    assert "vendor not found" in invoice.warnings


def test_the_name_beside_a_note_and_below_two() -> None:
    assert header(f"{'Thank you for your order!':<50}Acme Ltd\nLeeds").vendor == "Acme Ltd"
    assert header("|| Shree Ganesh ||\nSubject to Pune Jurisdiction\nAcme Ltd").vendor == "Acme Ltd"


@pytest.mark.parametrize(
    "line",
    ["Quality You Can Trust", "Your Trusted Partner", "Customer Satisfaction Is Our Goal", "Printing with passion for you",
     "Built to last.", "The best prices in town!", "Jai Shree Ram", "Thank you for\nyour order!"],
)  # fmt: skip
def test_a_slogan_gives_no_vendor_and_a_warning(line: str) -> None:
    invoice = header(f"{line}\nAcme Ltd")
    assert invoice.vendor is None
    assert "vendor not found" in invoice.warnings


@pytest.mark.parametrize(
    "name",
    ["Thank You Gifts Ltd", "Thank You Gifts", "Welcome Break Ltd", "Welcome Break", "Shree Ganesh Traders", "Shri Krishna Sweets",
     "Om Stores", "Jai Hind Motors", "Hari Krishna", "Laxmi Steel", "Subject To Change Ltd", "Subject Matter Experts", "Hello Fresh",
     "Dear Green Coffee", "Good Morning Bakery", "Merry Christmas Trees Ltd", "Your Move Estate Agents", "We Buy Any Car",
     "Toys R Us", "Quality You Can Trust Ltd", "In God We Trust Motors", "Yahoo!", "Redwood Supply Co.", "Vistula Sp. z o.o.",
     "Novak Stroje spol. s r.o.", "Harbour view cafe", "Hansen bygg og anlegg", "Made by Hand", "|| Acme Traders ||"],
)  # fmt: skip
def test_names_that_sound_like_a_note(name: str) -> None:
    assert header(name).vendor == name


def test_a_whole_text_in_the_first_line_is_not_the_vendor() -> None:
    invoice = header("Delivered goods stay ours " * 12 + "\nAcme Ltd")
    assert invoice.vendor is None
    assert "vendor not found" in invoice.warnings


# --- currencies in remarks --------------------------------------------------------------


def currency(lines: str, rows: str = "$") -> str | None:
    invoice = extract_invoice(
        f"Acme Ltd\nInvoice No: 88231\nDate: 2026-12-03\n\nDescription        Qty   Unit Price   Amount\n"
        f"Bolt               1     {rows}1,000.00     {rows}1,000.00\n{lines}\n",
        today=TODAY,
    )
    assert ("currency not found" in invoice.warnings) is (invoice.currency is None)
    return invoice.currency


@pytest.mark.parametrize(
    "total",
    ["Total $1,000.00 CAD", "Total CAD $1,000.00", "Total (CAD) $1,000.00", "Total CAD 1,000.00", "Total $1,000.00 CDN",
     "Total $1,000.00\nAmount Due $1,000.00 CAD", "Total $1,000.00\nAll amounts in CAD.", "Thank you         Total CAD $1,000.00",
     "Total CAD $1,000.00 (approx. USD 735.00)", "Total CAD 1,000.00\nTotal USD 735.00 (approx.)"],
)  # fmt: skip
@pytest.mark.parametrize("remark", ["Paid via USD 10 wire USD 5", "Bank fees of USD 15, USD 20 and USD 25 apply."])
def test_us_dollars_in_the_remarks_of_a_canadian_invoice(total: str, remark: str) -> None:
    assert currency(f"{total}\n{remark}") == "CAD"


def test_remarks_above_the_items() -> None:
    table = "Description        Qty   Unit Price   Amount\nBolt               1     $1,000.00     $1,000.00\n"
    for end in ("Total $1,000.00 CAD", "Total $1,000.00\nAll amounts in CAD."):
        text = f"Acme Ltd\nInvoice No: 1\nPaid via USD 10 wire USD 5\n\n{table}{end}\n"
        assert extract_invoice(text, today=TODAY).currency == "CAD"


def test_named_dollars_in_the_remarks() -> None:
    assert currency("Total C$1,000.00\nFees: US$10 and US$5, US$3, US$4") == "CAD"
    assert currency("Total US$1,000.00\nCanadian customers: C$20, C$30, C$40, C$50") == "USD"


@pytest.mark.parametrize("total", ["Total USD $1,000.00", "Total 1,000.00 USD", "Total US$1,000.00", "Total (USD) $1,000.00"])
@pytest.mark.parametrize("remark", ["Late fee CAD 20 or CAD 30", "Equivalent to CAD 1,350.00", "Approx. 1,350.00 CAD, rate CAD 1.35"])
def test_canadian_dollars_in_the_remarks_of_a_us_invoice(total: str, remark: str) -> None:
    assert currency(f"{total}\n{remark}") == "USD"


@pytest.mark.parametrize(
    ("lines", "expected"),
    [
        ("Total $1,000.00\nEquivalent to CAD 1,350.00", "USD"),
        ("Total $1,000.00\nExchange rate: 1 USD = 1.35 CAD", "USD"),
        ("Total $1,000.00\nPaid via USD 10 wire USD 5", "USD"),
        ("Total $1,000.00\nPlease pay CAD 1,000.00 by wire", "CAD"),
        ("Total $1,000.00\nLate fee CAD 20 or CAD 30", None),
        ("Total CAD 1,000.00\nTotal USD 735.00", None),
        ("Subtotal CAD 900.00\nHST CAD 100.00\nTotal CAD 1,000.00\nTotal USD 735.00", "CAD"),
    ],
)
def test_a_bare_dollar_and_two_currencies(lines: str, expected: str | None) -> None:
    assert currency(lines) == expected


def test_codes_in_the_rows_and_other_symbols() -> None:
    assert currency("Total $1,000.00\nPaid via USD 10 wire USD 5", rows="CAD ") == "CAD"
    assert currency("Total $1,000.00\nLate fee CAD 20, CAD 30, CAD 40", rows="USD ") == "USD"
    assert currency("Total \u00a31,000.00\nPaid via USD 10 wire USD 5", rows="\u00a3") == "GBP"
