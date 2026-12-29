"""Regression tests for the bugs found in the round 3 review and by the larger sample set."""

from __future__ import annotations

import time
from decimal import Decimal
from pathlib import Path

import pytest

from invoice_extractor import extract_invoice
from invoice_extractor.amounts import detect_currency
from invoice_extractor.cli import main

from .conftest import TODAY
from .helpers import HEAD, extract, rows

TABLE = "Description   Qty   Unit Price   Amount\nWidget   2   10.00   20.00\n"


# --- round-off sign ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("Round off (-)   0.60", "-0.60"),
        ("Round off (-) Rs. 0.60", "-0.60"),
        ("Less: Round off   0.60", "-0.60"),
        ("Rounded off (less)   0.60", "-0.60"),
        ("Round off (+)   0.40", "0.40"),
        ("Add: Round off   0.40", "0.40"),
        ("Round off   -0.60", "-0.60"),
        ("Less: Round off   -0.60", "-0.60"),  # the sign is not applied twice
    ],
)
def test_round_off_sign_written_in_words_or_brackets(line: str, expected: str) -> None:
    total = Decimal("23.60") + Decimal(expected)
    invoice = extract(TABLE + f"Subtotal 20.00\nGST 18% 3.60\n{line}\nTotal Rs. {total}\n")
    assert invoice.rounding == Decimal(expected)
    assert invoice.warnings == []


# --- credit note detection -----------------------------------------------------------


@pytest.mark.parametrize(
    "line",
    [
        "Credit note CN-9 applied   -5.00",
        "Credit note CN-9 of 2026-11-02 has been deducted",
        "Credit notes are issued within 14 days",
    ],
)
def test_a_line_about_a_credit_note_does_not_make_the_invoice_one(line: str) -> None:
    invoice = extract(TABLE + f"Subtotal 20.00\n{line}\nTotal $20.00\n", head="Acme Ltd\nInvoice No: INV-7\nDate: 2026-12-01\n")
    assert (invoice.document_type, invoice.invoice_number) == ("invoice", "INV-7")


@pytest.mark.parametrize(
    "title",
    ["CREDIT NOTE", "Credit Memo", "Tax Credit Note", "Credit Note No: CN-5", "Credit note CN-5", "CREDIT NOTE #CN-5",
     "Credit Note            Page 1 of 1"],
)
def test_credit_note_titles_are_still_recognised(title: str) -> None:
    text = f"Acme Ltd\n{title}\nCredit Note No: CN-5\nDate: 2026-12-01\n" + TABLE + "Total -20.00 EUR\n"
    invoice = extract_invoice(text, today=TODAY)
    assert (invoice.document_type, invoice.invoice_number) == ("credit_note", "CN-5")


def test_credit_memo_rows_with_a_positive_quantity_and_a_negative_amount_do_not_warn() -> None:
    text = (
        "Acme Ltd\nCREDIT MEMO\nCredit Memo #: CM-1\nDate: 2026-12-01\n"
        "Description   Qty   Unit Price   Amount\nReturned widget   50   $4.80   ($240.00)\nTotal ($240.00)\n"
    )
    invoice = extract_invoice(text, today=TODAY)
    assert rows(invoice) == [("Returned widget", "50", "4.80", "-240.00")]
    assert invoice.warnings == []
    # On an invoice the same row is still reported.
    as_invoice = extract("Description   Qty   Unit Price   Amount\nReturned widget   50   $4.80   ($240.00)\nTotal ($240.00)\n")
    assert any("50 x 4.80 = 240.00, but the amount is -240.00" in warning for warning in as_invoice.warnings)


# --- speed ---------------------------------------------------------------------------


def _many_pages(pages: int) -> str:
    header = "Description  Qty  Unit Price  Amount\n"
    return HEAD + header + f"Widget 2 5.00 10.00\nPage 1\n{header}" * pages + "Total  $5.00\n"


def test_time_grows_in_step_with_the_number_of_repeated_headers() -> None:
    """Looking up the next repeated header was linear in their number, so the whole was quadratic."""

    def seconds(pages: int) -> float:
        text = _many_pages(pages)
        best = float("inf")
        for _ in range(2):
            started = time.perf_counter()
            invoice = extract_invoice(text, today=TODAY)
            best = min(best, time.perf_counter() - started)
        assert len(invoice.line_items) == pages
        return best

    small, large = seconds(4_000), seconds(32_000)
    # Eight times the input: about 8 when linear, about 64 when quadratic.
    assert large / small < 24, f"{small:.2f} s -> {large:.2f} s"


# --- labels --------------------------------------------------------------------------


def test_consumption_tax_is_a_tax_line() -> None:
    invoice = extract(
        "Description   Qty   Unit Price   Amount\nTea set   3   ¥4,115   ¥12,345\n"
        "Subtotal ¥12,345\nConsumption tax (10%) ¥1,234\nTotal ¥13,579\n"
    )
    assert [(line.label, line.rate, line.amount) for line in invoice.taxes] == [
        ("Consumption tax", Decimal("10"), Decimal("1234"))
    ]
    assert invoice.warnings == []


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("To: Saltbush Cafe Supplies Pty Ltd      Terms: Net 14", "Saltbush Cafe Supplies Pty Ltd"),
        ("Buyer: Saltbush Cafe Supplies Pty Ltd", "Saltbush Cafe Supplies Pty Ltd"),
        ("Buyer\nSaltbush Cafe Supplies Pty Ltd", "Saltbush Cafe Supplies Pty Ltd"),
        ("To: 2026-12-31", None),  # the end of a period, not a customer
        ("To: 31 December 2026", None),
        ("Buyer's reference: 4411", None),
        ("Ship To: Dock 4\nTo: be collected", None),
    ],
)
def test_customer_after_to_or_buyer(line: str, expected: str | None) -> None:
    invoice = extract(TABLE + "Total $20.00\n", head=f"Acme Ltd\nInvoice No: 1\nDate: 2026-12-01\n{line}\n")
    assert invoice.customer == expected


def test_a_proper_customer_label_wins_over_a_bare_to() -> None:
    head = "Acme Ltd\nInvoice No: 1\nDate: 2026-12-01\nTo: Accounts department\nBill To: Example Corp\n"
    assert extract(TABLE + "Total $20.00\n", head=head).customer == "Example Corp"


def test_tax_registration_line_with_two_tax_names_is_not_a_tax() -> None:
    invoice = extract(TABLE + "Subtotal 20.00\nGST 5% 1.00\nTotal 21.00 CAD\n", head=HEAD + "GST/HST No: 000000000 RT0001\n")
    assert [(line.label, line.amount) for line in invoice.taxes] == [("GST", Decimal("1.00"))]
    assert invoice.warnings == []


def test_two_tax_names_with_an_amount_are_still_a_tax_line() -> None:
    invoice = extract(TABLE + "Subtotal 20.00\nGST/HST 13% 2.60\nTotal 22.60 CAD\n")
    assert invoice.tax == Decimal("2.60") and invoice.warnings == []


@pytest.mark.parametrize("header", ["Description of Goods", "Description of Services", "Description of goods / services"])
def test_description_of_goods_is_the_description_column(header: str) -> None:
    invoice = extract(
        f"Sl No  {header}         HSN     Qty      Rate         Amount\n"
        "1      Rotavator blade set, 42 pc   8432     25   4,860.00    1,21,500.00\nGrand Total Rs. 1,21,500.00\n"
    )
    assert rows(invoice) == [("Rotavator blade set, 42 pc", "25", "4860.00", "121500.00")]
    assert invoice.warnings == []


def test_sr_is_a_row_number_column() -> None:
    invoice = extract(
        "Sr  Description                 HSN    Qty        Rate        Amount\n"
        "1   Copper cable 2.5 sq mm      8544   150       86.77     13,015.50\nGrand Total Rs. 13,015.50\n"
    )
    assert rows(invoice) == [("Copper cable 2.5 sq mm", "150", "86.77", "13015.50")]
    assert invoice.warnings == []


# --- currency ------------------------------------------------------------------------


def test_rupees_before_a_negative_amount() -> None:
    assert detect_currency("Total      Rs. -58,800.00") == "INR"
    assert detect_currency("Total      Rs -58,800.00") == "INR"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Total NOK                 51 000,63", "NOK"),
        ("Amount due SEK: 1 250,00", "SEK"),
        ("Total EUR (1.250,00)", "EUR"),
        ("Total CAD drafting hours", None),  # no amount follows
        ("Price RON SMITH quoted", None),
    ],
)
def test_code_between_a_money_word_and_its_amount(text: str, expected: str | None) -> None:
    assert detect_currency(text) == expected


# --- thousands separated by points -----------------------------------------------------


def test_a_row_that_only_adds_up_with_points_as_thousands_is_read_that_way() -> None:
    invoice = extract(
        "Description                       Qty    Unit price          Amount\n"
        "Corrugated carton, 5-ply        2.000        12.500      25.000.000\n"
        "Kraft paper tape, 48 mm           300        18.000       5.400.000\n"
        "Subtotal                                              30.400.000 \u20ab\n"
        "Total                                                 30.400.000 \u20ab\n"
    )
    assert rows(invoice) == [
        ("Corrugated carton, 5-ply", "2000", "12500", "25000000"),
        ("Kraft paper tape, 48 mm", "300", "18000", "5400000"),
    ]
    assert invoice.warnings == []


def test_a_decimal_point_that_adds_up_stays_a_decimal_point() -> None:
    invoice = extract("Description   Qty   Unit Price   Amount\nCable   2.500   4.000   10.00\nTotal $10.00\n")
    assert rows(invoice) == [("Cable", "2.500", "4.000", "10.00")]


def test_a_row_that_adds_up_neither_way_keeps_its_warning() -> None:
    invoice = extract("Description   Qty   Unit Price   Amount\nCable   2.500   4.000   77.00\nTotal $77.00\n")
    assert rows(invoice) == [("Cable", "2.500", "4.000", "77.00")]
    assert any("'2.500' is ambiguous" in warning for warning in invoice.warnings)


# --- command line --------------------------------------------------------------------


def test_out_inside_the_input_folder_with_an_invoice_suffix_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Such a file would be read as an invoice by the next run."""
    (tmp_path / "a.txt").write_text(HEAD + TABLE + "Total $20.00\n", encoding="utf-8")
    assert main([str(tmp_path), "--format", "csv", "--out", str(tmp_path / "result.txt")]) == 2
    assert "would be read as an invoice" in capsys.readouterr().err
    assert not (tmp_path / "result.txt").exists()
    assert main([str(tmp_path), "--format", "csv", "--out", str(tmp_path / "result.csv"), "--quiet"]) == 0
    assert main([str(tmp_path), "--format", "csv", "--out", str(tmp_path / "result.csv"), "--quiet"]) == 0
