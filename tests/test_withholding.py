"""Withholding tax (TDS and the like) and reverse-charge notes."""

from __future__ import annotations

import json
import re
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from invoice_extractor import Invoice, extract_invoice
from invoice_extractor.batch import extract_path
from invoice_extractor.reader import read_text_file
from invoice_extractor.schema import batch_schema, invoice_schema
from invoice_extractor.validate import validate_invoice
from invoice_extractor.withholding import WITHHOLDING_KEYS, is_withholding_line

from .conftest import TODAY
from .helpers import extract, rows
from .test_accuracy_schema import _check, accuracy

ROOT = Path(__file__).resolve().parent.parent
INVOICES = ROOT / "samples" / "withholding" / "invoices"
EXPECTED = ROOT / "samples" / "withholding" / "expected"
_BLOCK = re.compile(r"^```(\w*)\n(.*?)^```$", re.MULTILINE | re.DOTALL)
ITEMS = "Description   Qty   Unit Price   Amount\nWidget   10   100.00   1,000.00\n\n"


def _values(invoice: Invoice) -> tuple[Any, ...]:
    return (
        None if invoice.withholding is None else str(invoice.withholding),
        None if invoice.withholding_rate is None else str(invoice.withholding_rate),
        invoice.withholding_label,
        None if invoice.amount_payable is None else str(invoice.amount_payable),
    )


# --- the samples ---------------------------------------------------------------------


def _sample_names() -> list[str]:
    return sorted(path.stem for path in INVOICES.glob("*.txt"))


def test_there_are_samples_with_answers() -> None:
    names = _sample_names()
    assert len(names) >= 8
    assert names == sorted(path.stem for path in EXPECTED.glob("*.json"))
    expected = [json.loads((EXPECTED / f"{name}.json").read_text(encoding="utf-8")) for name in names]
    for entry in expected:
        assert set(entry) == {*accuracy.FIELDS, *WITHHOLDING_KEYS}
    assert sum(entry["withholding"] is not None for entry in expected) >= 5
    assert sum(entry["reverse_charge"] is True for entry in expected) >= 3
    assert sum(entry["reverse_charge"] is False for entry in expected) >= 1
    assert sum(entry["amount_payable"] not in (None, entry["total"]) for entry in expected) >= 3
    assert sum(entry["amount_payable"] == entry["total"] for entry in expected) >= 2


@pytest.mark.parametrize("name", _sample_names())
def test_sample_is_read_as_its_answer_says_without_warnings(name: str) -> None:
    expected = json.loads((EXPECTED / f"{name}.json").read_text(encoding="utf-8"))
    invoice = extract_invoice(read_text_file(INVOICES / f"{name}.txt"), source=f"{name}.txt", today=TODAY)
    actual = invoice.to_dict()
    wrong = [field for field in accuracy.FIELDS if not accuracy.field_matches(field, expected, actual)]
    wrong += [key for key in WITHHOLDING_KEYS if expected[key] != actual.get(key)]
    assert wrong == [], {key: actual.get(key) for key in wrong}
    assert invoice.warnings == []
    _check(actual, invoice_schema(), invoice_schema())


def test_samples_as_a_folder_fit_the_batch_schema() -> None:
    data = extract_path(INVOICES, today=TODAY).to_dict()
    assert data["status"] == "ok" and data["summary"]["with_warnings"] == 0
    _check(data, batch_schema(), batch_schema())


# --- what is there today stays --------------------------------------------------------


def test_an_invoice_without_either_note_has_no_new_keys_and_none_in_python() -> None:
    invoice = extract(ITEMS + "Subtotal 1,000.00\nVAT 20% 200.00\nTotal 1,200.00 EUR\n")
    assert not set(invoice.to_dict()) & set(WITHHOLDING_KEYS)
    assert _values(invoice) == (None, None, None, None)
    assert invoice.withholding_base is None and invoice.reverse_charge is None
    assert invoice.warnings == []


def test_output_for_the_bundled_samples_is_unchanged() -> None:
    """No sample of the three older sets mentions either, so none may gain a key."""
    for folder in (accuracy.INVOICES, accuracy.HOLDOUT_INVOICES, accuracy.HOLDOUT2_INVOICES):
        for path in sorted(folder.glob("*.txt")):
            data = extract_invoice(read_text_file(path), today=TODAY).to_dict()
            assert not set(data) & set(WITHHOLDING_KEYS), path.name


# --- withholding ----------------------------------------------------------------------


def test_withholding_after_the_total_with_a_net_payable_line() -> None:
    invoice = extract(
        ITEMS + "Subtotal 1,000.00\nGST 18% 180.00\nTotal 1,180.00 INR\nLess: TDS @ 10% 100.00\nNet payable 1,080.00\n"
    )
    assert _values(invoice) == ("100.00", "10", "TDS", "1080.00")
    assert (invoice.subtotal, invoice.tax, invoice.total) == (Decimal("1000.00"), Decimal("180.00"), Decimal("1180.00"))
    assert invoice.warnings == []
    data = invoice.to_dict()
    assert {key: data[key] for key in WITHHOLDING_KEYS} == {
        "withholding": 100.0,
        "withholding_rate_percent": 10.0,
        "withholding_label": "TDS",
        "withholding_base": None,
        "amount_payable": 1080.0,
        "reverse_charge": None,
    }


def test_withholding_above_the_total_makes_the_total_the_amount_payable() -> None:
    invoice = extract(ITEMS + "Subtotal 1,000.00\nVAT 20% 200.00\nWithholding tax (15%) -150.00\nTotal 1,050.00 EUR\n")
    assert _values(invoice) == ("150.00", "15", "Withholding tax", "1050.00")
    assert invoice.total == Decimal("1050.00")
    assert invoice.warnings == []


def test_withholding_line_ends_the_item_table() -> None:
    invoice = extract(ITEMS.rstrip("\n") + "\nWithholding tax 10%   -100.00\nTotal   900.00 USD\n")
    assert rows(invoice) == [("Widget", "10", "100.00", "1000.00")]
    assert _values(invoice) == ("100.00", "10", "Withholding tax", "900.00")
    assert invoice.warnings == []


@pytest.mark.parametrize(
    ("line", "label", "amount", "rate"),
    [
        ("Less: TDS u/s 194J @ 10%   100.00", "TDS", "100.00", "10"),
        ("TDS (194C) 2%   20.00", "TDS", "20.00", "2"),
        ("T.D.S. @ 10%   100.00", "T.D.S.", "100.00", "10"),
        ("Tax deducted at source (TDS)   100.00", "Tax deducted at source (TDS)", "100.00", None),
        ("Less 5% WHT   50.00", "WHT", "50.00", "5"),
        ("Withholding tax: 75.00", "Withholding tax", "75.00", None),
        ("(-) Income tax withheld @ 8%   80.00", "Income tax withheld", "80.00", "8"),
        ("Tax withheld   (30.00)", "Tax withheld", "30.00", None),
        ("Backup withholding (24%)   -$240.00", "Backup withholding", "240.00", "24"),
        ("| Less: TDS @ 10% | 100.00 |", "TDS", "100.00", "10"),
        ("Less: TDS @ 10% 100.00", "TDS", "100.00", "10"),
        ("Withholding VAT 2%   20.00", "Withholding VAT", "20.00", "2"),
    ],
)
def test_ways_of_writing_a_withholding_line(line: str, label: str, amount: str, rate: str | None) -> None:
    invoice = extract(ITEMS + f"Subtotal 1,000.00\nTotal 1,000.00 USD\n{line}\n")
    assert _values(invoice)[:3] == (amount, rate, label)


@pytest.mark.parametrize(
    "line",
    [
        "TDS certificate no. 2026/118 will follow",
        "Withholding tax ID: 12345",
        "Withholding tax of 10% applies to all payments above 50,000.00",
        "TDS will be deducted by the customer as applicable",
        "Please do not deduct TDS; certificate 197 attached, valid until 100.00",
        "TDS rate: 10%",
        "Standard withholding rules apply   100.00",
        "Withholding agent: Example Corp   2026.00",
    ],
)
def test_lines_that_only_talk_about_withholding_are_not_an_amount(line: str) -> None:
    invoice = extract(ITEMS + f"Subtotal 1,000.00\nTotal 1,000.00 USD\n{line}\n")
    assert invoice.withholding is None and "withholding" not in invoice.to_dict()
    assert invoice.warnings == []


def test_tax_withheld_is_no_longer_added_as_a_tax() -> None:
    """Before, "Tax withheld" above the total was read as a tax line called "Tax"."""
    invoice = extract(ITEMS + "Subtotal 1,000.00\nTax withheld (10%)   -100.00\nTotal 900.00 USD\n")
    assert invoice.taxes == [] and invoice.tax is None
    assert _values(invoice) == ("100.00", "10", "Tax withheld", "900.00")
    assert invoice.warnings == []


def test_several_withholding_lines_add_up_and_a_repeated_one_counts_once() -> None:
    invoice = extract(
        ITEMS
        + "Subtotal 1,000.00\nSales Tax 16% 160.00\nTotal 1,160.00 PKR\n"
        + "Less: 5% WHT 50.00\nLess: Sales tax withheld 32.00\nNet amount due 1,078.00\n"
        + "\nSummary\nLess: 5% WHT 50.00\n"
    )
    assert _values(invoice) == ("82.00", None, "WHT + Sales tax withheld", "1078.00")
    assert invoice.warnings == []


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("Less: TDS CGST @ 1%   10.00", "Less: TDS SGST @ 1%   10.00"),
        ("TDS (CGST) 1%   10.00", "TDS (SGST) 1%   10.00"),
        ("TDS on CGST   10.00", "TDS on UTGST   10.00"),
        ("TDS u/s 194C @ 1%   10.00", "TDS u/s 194J @ 1%   10.00"),
    ],
)
def test_equal_amounts_withheld_for_different_taxes_both_count(first: str, second: str) -> None:
    body = ITEMS + f"Subtotal 1,000.00\nGST 18% 180.00\nTotal 1,180.00 INR\n{first}\n{second}\n"
    invoice = extract(body + "Net payable 1,160.00\n")
    assert _values(invoice) == ("20.00", None, "TDS", "1160.00")
    assert invoice.warnings == []
    # A summary that repeats them, or one of them without saying which, adds nothing.
    again = extract(body + f"Net payable 1,160.00\n\nSummary\n{first}\n{second}\nTDS   10.00\n")
    assert again.withholding == Decimal("20.00") and again.warnings == []


@pytest.mark.parametrize(
    "line",
    [
        "TDS under section 194",
        "TDS u/s 194",
        "TDS section 194, 195",
        "TDS (IT Act 1961)",
        "Withholding tax: section 1441",
    ],
)
def test_the_number_of_a_section_is_not_an_amount(line: str) -> None:
    invoice = extract(ITEMS + f"Subtotal 1,000.00\nTotal 1,000.00 USD\n{line}\n")
    assert invoice.withholding is None and invoice.warnings == []


def test_an_amount_after_the_number_of_a_section_is_read() -> None:
    for line in ("TDS u/s 194   100", "TDS under section 194 @ 10%   100.00", "TDS section 194, 195: 100.00"):
        invoice = extract(ITEMS + f"Subtotal 1,000.00\nTotal 1,000.00 USD\n{line}\n")
        assert invoice.withholding == Decimal("100"), line


@pytest.mark.parametrize(
    "name",
    [
        "TDS return filing",
        "Withholding tax advice",
        "TDS/GST return filing",
        "TDS & GST returns",
        "WHT compliance review",
        "TDS meter",
    ],
)
@pytest.mark.parametrize("piped", [False, True])
def test_an_item_named_after_a_withholding_tax_stays_in_a_table_without_quantities(name: str, piped: bool) -> None:
    table = [("Description", "Amount"), ("Consulting", "1,000.00"), (name, "500.00"), ("Bookkeeping", "300.00")]
    text = "".join(f"| {left} | {right} |\n" if piped else f"{left}    {right}\n" for left, right in table)
    invoice = extract(text + "\nTotal   1,800.00 INR\n")
    assert [(item.description, str(item.amount)) for item in invoice.line_items] == [
        ("Consulting", "1000.00"),
        (name, "500.00"),
        ("Bookkeeping", "300.00"),
    ]
    assert invoice.withholding is None and invoice.warnings == []


@pytest.mark.parametrize(
    "line",
    [
        "TDS   100.00",
        "Less: TDS   100.00",
        "TDS @ 10%   100.00",
        "TDS u/s 194J   100.00",
        "TDS 194IA   100.00",
        "TDS on professional fees   100.00",
        "TDS deducted by customer   100.00",
        "TDS (October)   100.00",
        "TDS amount   100.00",
        "Withholding tax Nigeria 10%   100.00",
        "Less: Withholding tax Nigeria   100.00",
        "Withholding tax Nigeria   -100.00",
        "Income tax withheld   100.00",
    ],
)
def test_a_withholding_line_still_ends_a_table_without_quantities(line: str) -> None:
    invoice = extract(f"Description    Amount\nConsulting    1,000.00\n{line}\nTotal   900.00 INR\n")
    assert [item.description for item in invoice.line_items] == ["Consulting"]
    assert invoice.withholding == Decimal("100.00") and invoice.amount_payable == Decimal("900.00")
    assert invoice.warnings == []


def test_the_base_stated_on_the_line_is_kept_and_checked() -> None:
    body = ITEMS + "Subtotal 1,000.00\nTotal 1,000.00 INR\nLess: TDS @ 10% on 400.00   {}\nNet payable {}\n"
    invoice = extract(body.format("40.00", "960.00"))
    assert invoice.withholding_base == Decimal("400.00") and invoice.withholding == Decimal("40.00")
    assert invoice.warnings == []
    wrong = extract(body.format("45.00", "955.00"))
    assert wrong.warnings == ["withholding 45.00 does not match 10% of 400.00 (40.00)"]


def test_net_amount_after_withholding_is_not_taken_for_the_subtotal() -> None:
    """Before, "Net amount receivable" was read as the subtotal when there was none."""
    invoice = extract(ITEMS + "Total 1,000.00 INR\nLess: TDS @ 10%   100.00\nNet amount receivable   900.00\n")
    assert invoice.subtotal is None and invoice.total == Decimal("1000.00")
    assert _values(invoice) == ("100.00", "10", "TDS", "900.00")
    assert invoice.warnings == []


def test_a_total_without_any_line_to_check_it_against() -> None:
    invoice = extract("Total 1,180.00 INR\nLess: TDS 100.00\nNet payable 1,080.00\n")
    assert _values(invoice) == ("100.00", None, "TDS", "1080.00")
    assert invoice.warnings == ["no line items found"]
    wrong = extract("Total 1,180.00 INR\nLess: TDS 100.00\nNet payable 1,000.00\n")
    assert wrong.warnings == [
        "no line items found",
        "amount payable 1000.00 does not match the total 1180.00 less withholding 100.00 (1080.00)",
    ]


@pytest.mark.parametrize(
    ("totals", "warning"),
    [
        (
            "Subtotal 1,000.00\nGST 18% 180.00\nTotal 1,180.00 INR\nLess: TDS @ 10% 100.00\nNet payable 1,180.00\n",
            "amount payable 1180.00 does not match the total 1180.00 less withholding 100.00 (1080.00)",
        ),
        (
            "Subtotal 1,000.00\nGST 18% 180.00\nTotal 1,180.00 INR\nLess: TDS @ 10% 100.00\nNet payable 1,090.00\n",
            "amount payable 1090.00 does not match the total 1180.00 less withholding 100.00 (1080.00)",
        ),
        (
            "Subtotal 1,000.00\nGST 18% 180.00\nTotal 1,180.00 INR\nLess: TDS @ 10% 150.00\nNet payable 1,030.00\n",
            "withholding 150.00 does not match 10% of 1000.00 (100.00)",
        ),
    ],
)
def test_figures_that_do_not_fit_the_withholding_are_reported(totals: str, warning: str) -> None:
    assert extract(ITEMS + totals).warnings == [warning]


def test_a_total_that_fits_neither_with_nor_without_the_withholding() -> None:
    invoice = extract(ITEMS + "Subtotal 1,000.00\nGST 18% 180.00\nLess: TDS @ 10% 100.00\nTotal 1,100.00 INR\n")
    assert invoice.warnings == [
        "totals do not add up: subtotal 1000.00 + tax 180.00 = 1180.00, but the total is 1100.00",
        "the total 1100.00 is neither 1180.00 nor that less withholding 100.00 (1080.00)",
    ]


def test_withholding_rounded_to_a_whole_unit_is_accepted() -> None:
    invoice = extract(
        "Description   Qty   Unit Price   Amount\nWidget   1   12,345.50   12,345.50\n\n"
        "Total 12,345.50 INR\nLess: TDS @ 10%   1,235.00\nNet payable 11,110.50\n"
    )
    assert invoice.warnings == []


def test_withholding_on_a_credit_note_reduces_the_credit() -> None:
    invoice = extract_invoice(
        "Acme Ltd\nCredit Note No: CN-7\nDate: 2026-12-01\n\n"
        "Description   Qty   Unit Price   Amount\nWidget returned   10   100.00   -1,000.00\n\n"
        "Subtotal -1,000.00\nTDS @ 10% reversed   100.00\nTotal credit -900.00 INR\n",
        today=TODAY,
    )
    assert invoice.document_type == "credit_note"
    assert _values(invoice) == ("100.00", "10", "TDS", "-900.00")
    assert invoice.warnings == []


def test_decimal_commas_and_spaces_in_the_withholding_amount() -> None:
    invoice = extract(
        "Description   Qty   Unit Price   Amount\nWidget   10   1 250,00   12 500,00\n\n"
        "Subtotal 12 500,00\nWithholding tax 15%   -1 875,00\nTotal 10 625,00 EUR\n"
    )
    assert _values(invoice) == ("1875.00", "15", "Withholding tax", "10625.00")
    assert invoice.warnings == []


def test_an_amount_that_cannot_be_read_is_a_warning() -> None:
    invoice = extract(ITEMS + "Subtotal 1,000.00\nTotal 1,000.00 USD\nLess: TDS @ 10%   1,2345.00\n")
    assert invoice.withholding is None
    assert invoice.warnings == ["could not read the amount '1,2345.00' in 'Less: TDS @ 10% 1,2345.00'"]


def test_a_number_too_long_to_be_an_amount_is_named() -> None:
    invoice = extract(ITEMS + "Subtotal 1,000.00\nTotal 1,000.00 USD\nLess: TDS   1234567890123456\n")
    assert "withholding has more than 15 digits and is probably not an amount" in invoice.warnings


def test_validate_invoice_works_on_an_invoice_built_by_hand() -> None:
    invoice = extract(ITEMS + "Subtotal 1,000.00\nTotal 1,000.00 USD\n")
    invoice.withholding, invoice.amount_payable = Decimal("100"), Decimal("900")
    assert validate_invoice(invoice, today=TODAY) == []
    invoice.amount_payable = Decimal("950")
    assert validate_invoice(invoice, today=TODAY) == [
        "amount payable 950.00 does not match the total 1000.00 less withholding 100.00 (900.00)"
    ]


# --- reverse charge -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("note", "expected"),
    [
        ("Reverse charge: VAT to be accounted for by the recipient.", True),
        ("VAT reverse-charge applies (Article 196, Directive 2006/112/EC)", True),
        ("Tax payable under RCM by the recipient", True),
        ("Reverse charge applicable: Yes", True),
        ("Reverse Charge (Y/N): Y", True),
        ("The customer is liable for the VAT on this supply.", True),
        ("GST to be paid by the recipient of the service", True),
        ("Reverse Charge: No", False),
        ("Reverse Charge (Y/N): N", False),
        ("Whether tax is payable under reverse charge: No", False),
        ("Reverse charge - Not applicable", False),
        ("This supply is not subject to reverse charge.", False),
        ("Reverse charge does not apply.", False),
        # Another field may follow the answer on the same line.
        ("Reverse Charge : No        Place of Supply : Delhi", False),
        ("Reverse Charge: N    State Code: 07", False),
        ("Reverse Charge : No\tPlace of Supply : Delhi", False),
        ("| Reverse Charge | No | Place of Supply | Delhi |", False),
        ("Reverse Charge: No Place of Supply: Delhi", False),
        ("Reverse Charge: No, GSTIN 07AAACB1234C1Z5", False),
        ("Reverse charge: No. VAT is charged at the standard rate.", False),
        ("Reverse Charge : N/A       Place of Supply : Delhi", False),
        ("Whether tax is payable on reverse charge basis: No", False),
        ("Whether the tax is payable on reverse charge basis (Yes/No) : No    E-way Bill: 12", False),
        ("Reverse Charge : Yes       Place of Supply : Delhi", True),
        ("Place of Supply : Delhi    Reverse Charge : Y    State Code : 07", True),
        # "No" that belongs to the next word is not an answer.
        ("Reverse charge: No VAT charged, customer to account for it", True),
        ("Reverse charge: No VAT charged: see Article 196", True),
        ("Thank you for your business.", None),
        ("Battery charge reversed on request", None),
        ("Our RCMP liaison will call", None),
    ],
)
def test_reverse_charge_notes(note: str, expected: bool | None) -> None:
    invoice = extract(ITEMS + f"Subtotal 1,000.00\nTotal 1,000.00 EUR\n\n{note}\n")
    assert invoice.reverse_charge is expected
    assert invoice.to_dict().get("reverse_charge") is expected
    assert invoice.warnings == []


def test_an_answer_wins_over_a_mention_and_the_note_may_be_in_the_table() -> None:
    answered = extract(
        "Reverse charge: No\n" + ITEMS + "Total 1,000.00 EUR\n\nSupplies under reverse charge are marked as such.\n"
    )
    assert answered.reverse_charge is False
    in_table = extract(
        "Description   Qty   Unit Price   Amount\nConsulting (reverse charge)   10   100.00   1,000.00\n\n"
        "Total 1,000.00 EUR\n"
    )
    assert in_table.reverse_charge is True


def test_tax_shown_for_information_under_reverse_charge_is_not_added() -> None:
    body = ITEMS + "Subtotal 1,000.00\nVAT @ 20% 200.00\nTotal {} GBP\n\n{}\n"
    note = "Reverse charge: customer to pay the VAT to HMRC."
    invoice = extract(body.format("1,000.00", note))
    assert (invoice.tax, invoice.total, invoice.reverse_charge) == (Decimal("200.00"), Decimal("1000.00"), True)
    assert invoice.warnings == []
    # Without the note this is the mistake it always was.
    assert extract(body.format("1,000.00", "")).warnings == [
        "totals do not add up: subtotal 1000.00 + tax 200.00 = 1200.00, but the total is 1000.00"
    ]
    # The opposite: the note is there, and the tax was charged anyway.
    assert extract(body.format("1,200.00", note)).warnings == [
        "reverse charge is noted, but tax 200.00 is added to the total"
    ]
    assert extract(body.format("1,200.00", "Reverse charge: No")).warnings == []


def test_an_answer_followed_by_another_field_does_not_hide_a_wrong_total() -> None:
    body = ITEMS + "Subtotal 1,000.00\nGST 18% 180.00\nTotal {} INR\nReverse Charge : No      Place of Supply : Delhi\n"
    assert extract(body.format("1,180.00")).warnings == []
    assert extract(body.format("1,000.00")).warnings == [
        "totals do not add up: subtotal 1000.00 + tax 180.00 = 1180.00, but the total is 1000.00"
    ]


def test_reverse_charge_and_withholding_together() -> None:
    invoice = extract(
        ITEMS + "Total 1,000.00 INR\nGST payable by recipient under reverse charge (RCM)\n"
        "Less: TDS @ 10%   100.00\nNet amount receivable   900.00\n"
    )
    assert invoice.reverse_charge is True and _values(invoice) == ("100.00", "10", "TDS", "900.00")
    assert invoice.taxes == [] and invoice.warnings == []


# --- properties -----------------------------------------------------------------------

_cents = st.integers(min_value=1, max_value=10**9).map(lambda value: Decimal(value) / 100)
_rates = st.sampled_from(["1", "2", "5", "7.5", "10", "15", "20", "24", "30"])
_labels = st.sampled_from(["TDS", "Less: TDS", "Withholding tax", "WHT", "Tax withheld", "Less: Income tax withheld"])


def _money(value: Decimal, grouped: bool) -> str:
    return f"{value:,.2f}" if grouped else f"{value:.2f}"


@given(amount=_cents, rate=_rates, label=_labels, grouped=st.booleans(), gross_first=st.booleans(), gap=st.booleans())
def test_a_consistent_withholding_is_read_back_and_never_warned_about(
    amount: Decimal, rate: str, label: str, grouped: bool, gross_first: bool, gap: bool
) -> None:
    withheld = (amount * Decimal(rate) / 100).quantize(Decimal("0.01"))
    net = amount - withheld
    line = f"{label} @ {rate}%{'   ' if gap else ' '}{_money(withheld, grouped)}"
    table = f"Description   Amount\nServices   {_money(amount, grouped)}\n\n"
    if gross_first:
        totals = f"Total   {_money(amount, grouped)}\n{line}\nNet payable   {_money(net, grouped)}\n"
    else:
        totals = f"Subtotal   {_money(amount, grouped)}\n{line}\nTotal   {_money(net, grouped)}\n"
    invoice = extract(table + totals + "Currency: USD\n")
    assert invoice.withholding == withheld and invoice.withholding_rate == Decimal(rate)
    assert invoice.amount_payable == net
    assert invoice.total == (amount if gross_first else net)
    assert invoice.warnings == [], invoice.warnings
    _check(invoice.to_dict(), invoice_schema(), invoice_schema())


@given(line=st.text(alphabet=st.characters(blacklist_categories=["Cs"]), max_size=80))
def test_recognising_a_line_never_fails(line: str) -> None:
    assert is_withholding_line(line) in (True, False)


@given(
    body=st.lists(
        st.one_of(
            st.text(alphabet=" abcTDSWHT%@:.,-()0123456789|\t", max_size=40),
            st.sampled_from(
                ["Less: TDS @ 10%", "Withholding tax", "Reverse charge", "Net payable", "Total", "RCM: No", "1,00.0"]
            ),
        ),
        max_size=8,
    )
)
def test_extraction_never_fails_and_always_fits_the_schema(body: list[str]) -> None:
    invoice = extract_invoice("\n".join(body), today=TODAY)
    data = invoice.to_dict()
    _check(data, invoice_schema(), invoice_schema())
    present = set(data) & set(WITHHOLDING_KEYS)
    assert present in (set(), set(WITHHOLDING_KEYS))
    if invoice.withholding is not None:
        assert invoice.withholding >= 0 and invoice.withholding_label
    assert json.loads(json.dumps(data)) == data


# --- the feature page -----------------------------------------------------------------


def test_feature_page_shows_what_the_tool_prints(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from invoice_extractor.cli import main
    from invoice_extractor.export import to_json

    page = (ROOT / "docs" / "features" / "withholding.md").read_text(encoding="utf-8")
    blocks = [block for language, block in _BLOCK.findall(page) if language == "text"]
    for name in ("meghdoot-MC-2026-0412", "stonegate-SG-1054"):
        text = read_text_file(INVOICES / f"{name}.txt")
        printed = to_json([extract_invoice(text, source=f"{name}.txt", today=TODAY)])
        assert any(printed.endswith(block) for block in blocks), name
    # A Windows checkout has \r\n in the sample; the page was read with \n.
    sample = read_text_file(INVOICES / "meghdoot-MC-2026-0412.txt").replace("\r\n", "\n")
    assert any(block in sample for block in blocks)
    wrong = tmp_path / "wrong-net.txt"
    wrong.write_text(sample.replace("Rs. 1,32,300.00", "Rs. 1,32,000.00"), encoding="utf-8", newline="\n")
    assert main([str(wrong), "--strict"]) == 1
    assert capsys.readouterr().err in blocks
    for key in WITHHOLDING_KEYS:
        assert f"| `{key}` |" in page
    for name in ("docs/features/withholding.md", "CHANGELOG.md"):
        text = " ".join((ROOT / name).read_text(encoding="utf-8").split())
        assert "139 of 168" in text or "139 of their 168" in text


def test_amount_payable_that_differs_from_a_total_already_net() -> None:
    invoice = extract(ITEMS + "Subtotal 1,000.00\nLess: TDS @ 10% 100.00\nTotal 900.00 INR\n")
    assert invoice.amount_payable == Decimal("900.00")
    invoice.amount_payable = Decimal("850")
    assert validate_invoice(invoice, today=TODAY) == [
        "amount payable 850.00 does not match the total 900.00, which is already less withholding 100.00"
    ]


# --- the amount of tax on reverse charge ------------------------------------------------

INDIAN = (
    "TAX INVOICE\nKaveri Traders\nInvoice No: KT-5\nDate: 14-12-2026\nBill To: Orion Foods Pvt Ltd\n\n"
    "Description        HSN     Qty   Rate      Amount\nSteel sheet        7208    10    1,000.00  10,000.00\n\n"
    "Total Amount Before Tax        Rs. 10,000.00\nAdd : CGST 9%                     900.00\n"
    "Add : SGST 9%                     900.00\nTotal Amount After Tax         {total}\n{line}\n"
)


@pytest.mark.parametrize(
    "line",
    ["GST Payable on Reverse Charge       0.00", "GST Payable on Reverse Charge       0", "GST on Reverse Charge      Rs. 0.00",
     "GST on Reverse Charge: Rs. 0/-", "GST Payable on Reverse Charge    \u20b90.00", "GST Payable on Reverse Charge   0.00 INR",
     "GST Payable on Reverse Charge (RCM)   0.00", "GST Payable on Reverse Charge | 0.00", "GST Payable on Reverse Charge    -",
     "GST Payable on Reverse Charge    Nil", "Amount of Tax Subject to Reverse Charge: 0.00",
     "Tax payable under reverse charge: Rs. 0.00"],
)  # fmt: skip
def test_no_tax_on_reverse_charge_means_it_does_not_apply(line: str) -> None:
    right = extract_invoice(INDIAN.format(total="11,800.00", line=line), today=TODAY)
    assert (right.reverse_charge, right.warnings) == (False, [])
    wrong = extract_invoice(INDIAN.format(total="10,000.00", line=line), today=TODAY)
    assert any("totals do not add up" in warning for warning in wrong.warnings)


@pytest.mark.parametrize(
    "line",
    ["GST Payable on Reverse Charge    1,800.00", "GST Payable on Reverse Charge    0.50", "GST payable on reverse charge",
     "VAT reverse charge   0.00", "VAT 0% reverse charge    0.00", "VAT under reverse charge   0.00", "Reverse charge: VAT 0%",
     "GST Payable on Reverse Charge    0.00\nReverse Charge: Yes"],
)  # fmt: skip
def test_reverse_charge_that_still_applies(line: str) -> None:
    assert extract_invoice(INDIAN.format(total="11,800.00", line=line), today=TODAY).reverse_charge is True
