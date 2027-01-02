"""Whole-document cases: credit notes, currencies, inclusive tax, rounding, huge numbers."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from invoice_extractor import Invoice, LineItem, TaxLine, extract_invoice
from invoice_extractor.amounts import detect_currency, detect_style, minor_unit, parse_amount
from invoice_extractor.cli import main, process_path
from invoice_extractor.validate import validate_invoice

from .conftest import TODAY
from .helpers import HEAD, extract

CREDIT_HEAD = "Acme Ltd\nCredit Note No: CN-5\nDate: 2026-12-01\n"


# --- numbers with too many digits -------------------------------------------------


def test_a_forty_digit_total_is_a_warning_not_a_crash() -> None:
    invoice = extract("Description  Amount\nWidget  $10.00\nTotal  $" + "9" * 40 + ".00\n")
    assert invoice.warnings == ["total has more than 15 digits and is probably not an amount"]
    assert invoice.line_items[0].amount == Decimal("10.00")


def test_a_huge_number_does_not_stop_the_batch(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    good = HEAD + "Description  Amount\nWidget  $10.00\nTotal  $10.00\n"
    (tmp_path / "a-good.txt").write_text(good, encoding="utf-8")
    (tmp_path / "b-huge.txt").write_text(good.replace("Total  $10.00", "Total  $" + "9" * 40), encoding="utf-8")
    (tmp_path / "c-good.txt").write_text(good, encoding="utf-8")

    assert main([str(tmp_path), "--format", "csv"]) == 0
    captured = capsys.readouterr()
    assert [line.split(",")[0] for line in captured.out.splitlines()[1:]] == ["a-good.txt", "b-huge.txt", "c-good.txt"]
    assert "warning: b-huge.txt: total has more than 15 digits" in captured.err


def test_a_number_with_thousands_of_digits_is_not_read() -> None:
    invoice = extract("Description  Amount\nWidget  $10.00\nTotal  " + "9" * 5000 + "\n")
    assert invoice.total is None
    assert any(warning.startswith("could not read the amount '999") for warning in invoice.warnings)
    assert all(len(warning) < 200 for warning in invoice.warnings)


def test_a_file_that_cannot_be_processed_is_skipped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import invoice_extractor.batch as cli

    real = cli.extract_invoice

    def flaky(text: str, **kwargs: object) -> Invoice:
        if "boom" in text:
            raise ArithmeticError("boom")
        return real(text, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(cli, "extract_invoice", flaky)
    (tmp_path / "a.txt").write_text("boom", encoding="utf-8")
    (tmp_path / "b.txt").write_text(HEAD, encoding="utf-8")
    invoices, skipped = process_path(tmp_path)
    assert [invoice.source for invoice in invoices] == ["b.txt"]
    assert skipped == ["a.txt: skipped (could not be processed: ArithmeticError: boom)"]


# --- credit notes ---------------------------------------------------------------


def test_credit_note_with_a_discount_validates_clean() -> None:
    invoice = extract(
        "Description  Amount\nRefund widget  -$100.00\nSubtotal  -$100.00\nDiscount  -$10.00\nTotal  -$90.00\n",
        head=CREDIT_HEAD,
    )
    assert invoice.invoice_number == "CN-5"
    assert invoice.document_type == "credit_note"
    assert invoice.to_dict()["document_type"] == "credit_note"
    assert (invoice.subtotal, invoice.discount, invoice.total) == (Decimal("-100.00"), Decimal("10.00"), Decimal("-90.00"))
    assert invoice.warnings == []


def test_credit_note_takes_its_own_number_not_the_invoice_it_refers_to() -> None:
    head = "Acme Ltd\nCREDIT NOTE\nOriginal Invoice No: INV-77\nCredit Note #: CN-9\nDate: 2026-12-01\n"
    invoice = extract("Description  Amount\nRefund  -5.00\nTotal  -5.00 EUR\n", head=head)
    assert (invoice.document_type, invoice.invoice_number, invoice.warnings) == ("credit_note", "CN-9", [])


def test_credit_note_number_below_its_title() -> None:
    head = "Acme Ltd\nCredit Memo\nCM-2026-4\nDate: 2026-12-01\n"
    invoice = extract("Description  Amount\nRefund  -5.00\nTotal  -5.00 EUR\n", head=head)
    assert (invoice.document_type, invoice.invoice_number) == ("credit_note", "CM-2026-4")


def test_credit_note_arithmetic_is_still_checked() -> None:
    invoice = extract(
        "Description  Amount\nRefund  -$100.00\nSubtotal  -$100.00\nDiscount  -$10.00\nTotal  -$110.00\n",
        head=CREDIT_HEAD,
    )
    assert invoice.warnings == [
        "totals do not add up: subtotal -100.00 + discount 10.00 = -90.00, but the total is -110.00"
    ]


def test_an_ordinary_invoice_is_not_a_credit_note() -> None:
    invoice = extract("Description  Amount\nWidget  5.00\nTotal  5.00 EUR\nA credit note follows for returns.\n")
    assert invoice.document_type == "invoice"
    negative = extract("Description  Amount\nRefund  -5.00\nTotal  -5.00 EUR\n")
    assert negative.warnings == ["total -5.00 is negative"]


# --- currencies without cents ---------------------------------------------------


def test_minor_units() -> None:
    assert minor_unit("JPY") == minor_unit("KRW") == minor_unit("VND") == Decimal(1)
    assert minor_unit("USD") == minor_unit(None) == Decimal("0.01")


def test_yen_tax_rounded_to_whole_yen_validates_clean() -> None:
    invoice = extract("Description  Amount\nWidget  \u00a51234\nSubtotal  \u00a51234\nTax (10%)  \u00a5123\nTotal  \u00a51357\n")
    assert (invoice.currency, invoice.tax, invoice.total) == ("JPY", Decimal("123"), Decimal("1357"))
    assert invoice.warnings == []


def test_yen_mismatch_is_still_reported_in_whole_yen() -> None:
    invoice = extract("Description  Amount\nWidget  \u00a51234\nSubtotal  \u00a51234\nTax (10%)  \u00a5130\nTotal  \u00a51364\n")
    assert invoice.warnings == ["tax 130 does not match 10% of 1234 (123)"]


def test_dollar_tolerance_is_unchanged() -> None:
    invoice = extract("Description  Amount\nWidget  $1234.00\nSubtotal  $1234.00\nTax (10%)  $123.00\nTotal  $1357.00\n")
    assert invoice.warnings == ["tax 123.00 does not match 10% of 1234.00 (123.40)"]


# --- tax that is already in the total ---------------------------------------------


@pytest.mark.parametrize(
    "tax_line",
    [
        "VAT included (20%)  $20.00",
        "Includes VAT (20%)  $20.00",
        "Incl. VAT 20%  $20.00",
        "Of which VAT 20%  $20.00",
        "VAT 20% (incl.)  $20.00",
    ],
)
def test_included_tax_is_not_added_again(tax_line: str) -> None:
    invoice = extract(f"Description  Amount\nWidget  $120.00\nTotal  $120.00\n{tax_line}\n")
    assert invoice.tax_inclusive is True
    assert (invoice.tax, invoice.tax_rate, invoice.total) == (Decimal("20.00"), Decimal("20"), Decimal("120.00"))
    assert invoice.warnings == []


def test_included_tax_with_a_net_subtotal() -> None:
    invoice = extract(
        "Description  Amount\nWidget  $100.00\nSubtotal  $100.00\nTotal  $120.00\nIncludes VAT (20%)  $20.00\n"
    )
    assert (invoice.tax_inclusive, invoice.warnings) == (True, [])


def test_included_tax_that_does_not_fit_is_reported() -> None:
    invoice = extract("Description  Amount\nWidget  $120.00\nTotal  $150.00\nVAT included (20%)  $20.00\n")
    assert invoice.warnings == [
        "totals do not add up: subtotal 120.00 = 120.00 (tax 20.00 included), but the total is 150.00",
    ]


def test_ordinary_tax_is_not_inclusive() -> None:
    invoice = extract("Description  Amount\nWidget  $100.00\nVAT (20%)  $20.00\nTotal  $120.00\n")
    assert (invoice.tax_inclusive, invoice.warnings) == (False, [])
    assert invoice.to_dict()["tax_inclusive"] is False


# --- decimal-comma documents ------------------------------------------------------


def test_point_groups_thousands_in_a_decimal_comma_document() -> None:
    invoice = extract(
        "Description  Qty  Unit Price  Amount\nWidget  1  2.500,00  2.500,00\nGadget  1  500,00  500,00\nTotal 3.000 EUR\n"
    )
    assert (invoice.total, invoice.warnings) == (Decimal("3000"), [])


def test_point_stays_a_decimal_point_elsewhere() -> None:
    invoice = extract("Description  Qty  Unit Price  Amount\nWidget  1  2,500.00  2,500.00\nTotal 3.000 EUR\n")
    assert invoice.total == Decimal("3.000")
    assert "total '3.000' is ambiguous; read as 3.000 (decimal point), not 3000" in invoice.warnings


def test_parse_amount_with_a_style() -> None:
    comma = detect_style("2.500,00")
    assert parse_amount("3.000", comma) == Decimal("3000")
    assert parse_amount("3.00", comma) == Decimal("3.00")
    assert parse_amount("0.125", comma) == Decimal("0.125")
    assert parse_amount("3.000") == parse_amount("3.000", detect_style("2,500.00")) == Decimal("3.000")


# --- currency codes in ordinary words -----------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("CAD drafting services  $500.00", "USD"),
        ("Drafting (CAD)  $500.00", "USD"),
        ("Contact: RON SMITH\nTotal 500.00", None),
        ("AED defibrillator pads  2  10.00", None),
        ("Amount (CAD)\nWidget  $500.00", "CAD"),
        ("All amounts are in CAD\nWidget  $500.00", "CAD"),
        ("Description      Amount      CAD\nWidget  $500.00", "CAD"),
        ("Total: 500.00 RON", "RON"),
        ("Total (500.00) EUR", "EUR"),
        ("Currency: CHF\nCAD drafting  500.00", "CHF"),
    ],
)
def test_currency_codes_need_a_money_context(text: str, expected: str | None) -> None:
    assert detect_currency(text) == expected


# --- round-off lines ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("Round off  -0.40", "-0.40"),
        ("Rounding  (0.40)", "-0.40"),
        ("Rounded off  \u22120.40", "-0.40"),
        ("Round-off  - 0.40", "-0.40"),
        ("Rounding adjustment  0.40-", "-0.40"),
    ],
)
def test_round_off_is_read_and_part_of_the_total(line: str, expected: str) -> None:
    invoice = extract(f"Description  Amount\nWidget  $100.40\nSubtotal  $100.40\n{line}\nTotal  $100.00\n")
    assert invoice.rounding == Decimal(expected)
    assert invoice.to_dict()["rounding"] == float(expected)
    assert invoice.warnings == []


def test_round_up_and_a_wrong_round_off() -> None:
    up = extract("Description  Amount\nWidget  \u20b999.60\nSubtotal  \u20b999.60\nRound off  0.40\nTotal  \u20b9100.00\n")
    assert (up.rounding, up.warnings) == (Decimal("0.40"), [])
    wrong = extract("Description  Amount\nWidget  $100.40\nSubtotal  $100.40\nRound off  -0.40\nTotal  $101.00\n")
    assert wrong.warnings == [
        "totals do not add up: subtotal 100.40 - rounding 0.40 = 100.00, but the total is 101.00"
    ]


def test_without_a_round_off_line_rounding_is_null() -> None:
    invoice = extract("Description  Amount\nRound off tool  $5.00\nTotal  $5.00\n")
    assert invoice.rounding is None
    assert [item.description for item in invoice.line_items] == ["Round off tool"]


def test_validate_api_with_rounding_and_inclusive_tax() -> None:
    invoice = Invoice(
        invoice_number="1",
        invoice_date=TODAY,
        vendor="V",
        currency="JPY",
        line_items=[LineItem("a", Decimal(1100))],
        tax=Decimal(100),
        taxes=[TaxLine("Tax", Decimal(100), Decimal(10))],
        tax_inclusive=True,
        rounding=Decimal(-100),
        total=Decimal(1000),
    )
    assert validate_invoice(invoice, today=TODAY) == []


# --- registration numbers -------------------------------------------------------------


def test_three_letter_vat_registration_is_not_a_tax_amount() -> None:
    invoice = extract("VAT: CHE-000.000.000 MWST\nDescription  Amount\nWidget  100.00\nVAT 8.1%  8.10\nTotal  108.10 CHF\n")
    assert [(line.label, line.amount) for line in invoice.taxes] == [("VAT", Decimal("8.10"))]
    assert invoice.warnings == []


@pytest.mark.parametrize("line", ["VAT: EUR 20.00", "VAT USD 20.00", "Tax: TRY 20.00"])
def test_tax_with_a_currency_code_is_still_a_tax(line: str) -> None:
    invoice = extract(f"Description  Amount\nWidget  100.00\n{line}\nTotal  120.00\n")
    assert (invoice.tax, invoice.warnings) == (Decimal("20.00"), [])


# --- credit notes named on an invoice -------------------------------------------------


@pytest.mark.parametrize(
    ("row", "remark"),
    [
        ("Credit note CN-9           1      -$20.00  -$20.00", ""),
        ("Credit note CN-9                            -$20.00", ""),
        ("Goodwill                   1      -$20.00  -$20.00", "Credit note CN-9          -$20.00"),
        ("Goodwill                   1      -$20.00  -$20.00", "Credit note: issued on request within 14 days"),
        ("Goodwill                   1      -$20.00  -$20.00", "Credit note: none"),
    ],
)
@pytest.mark.parametrize("title", ["INVOICE\n", ""])
def test_a_credit_note_on_an_invoice_does_not_change_its_type(title: str, row: str, remark: str) -> None:
    text = (
        f"Acme Ltd\n{title}Invoice No: INV-7\nDate: 2026-12-01\nBill To: Harbour Ltd\n\n"
        "Description              Qty   Unit price   Amount\n"
        f"Maintenance                2       $50.00  $100.00\n{row}\n"
        f"Subtotal                                    $80.00\nTotal                                       $80.00\n\n{remark}\n"
    )
    invoice = extract_invoice(text, today=TODAY)
    assert (invoice.document_type, invoice.invoice_number) == ("invoice", "INV-7")
    assert invoice.warnings == []


@pytest.mark.parametrize("line", ["Credit Note: none", "Credit Note no longer issued", "INVOICE\nCredit note no. CN-9"])
def test_a_credit_note_in_the_header_of_an_invoice(line: str) -> None:
    invoice = extract_invoice(f"Acme Ltd\n{line}\nInvoice No: INV-7\nDate: 2026-12-01\n", today=TODAY)
    assert (invoice.document_type, invoice.invoice_number) == ("invoice", "INV-7")


@pytest.mark.parametrize(
    "lines",
    ["CREDIT NOTE", "Credit Note No: CN-9", "Credit Note: CN-9", "Invoice No: INV-7\nCREDIT NOTE", "CREDIT NOTE - COPY",
     "Credit Note No: CN 9"],
)  # fmt: skip
def test_the_title_of_a_credit_note(lines: str) -> None:
    table = "Description     Amount\nGoods returned   20.00\nTotal            20.00\n"
    invoice = extract_invoice(f"Acme Ltd\n{lines}\nDate: 2026-12-01\n{table}", today=TODAY)
    assert invoice.document_type == "credit_note"


@pytest.mark.parametrize(
    ("prefix", "currency"), [("CAD $", "CAD"), ("CAD$", "CAD"), ("AUD $", "AUD"), ("CDN $", "CAD"), ("$", "USD")]
)
def test_a_code_before_the_dollar_sign(prefix: str, currency: str) -> None:
    text = (
        "Acme Ltd\nInvoice No: INV-7\nDate: 2026-12-01\n\nDescription              Qty   Unit price   Amount\n"
        f"Maintenance                2       {prefix}50.00  {prefix}100.00\nTotal                       {prefix}100.00\n"
    )
    invoice = extract_invoice(text, today=TODAY)
    assert (invoice.currency, invoice.total) == (currency, Decimal("100.00"))
    assert [item.amount for item in invoice.line_items] == [Decimal("100.00")]
