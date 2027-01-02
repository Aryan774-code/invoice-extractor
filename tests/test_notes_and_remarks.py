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
