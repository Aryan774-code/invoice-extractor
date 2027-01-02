"""Several tax lines on one invoice and how they reconcile."""

from __future__ import annotations

import csv
import io
from decimal import Decimal

import pytest

from invoice_extractor.export import to_csv

from .helpers import extract

ITEMS = "Description  Amount\nWork  1000.00\n"


def warnings_for(totals: str) -> list[str]:
    return extract(ITEMS + totals).warnings


def test_cgst_and_sgst() -> None:
    invoice = extract(ITEMS + "Subtotal 1000.00\nAdd: CGST @ 9%  90.00\nAdd: SGST @ 9%  90.00\nTotal INR 1,180.00\n")
    assert [(t.label, t.rate, t.amount) for t in invoice.taxes] == [
        ("CGST", Decimal("9"), Decimal("90.00")),
        ("SGST", Decimal("9"), Decimal("90.00")),
    ]
    assert invoice.tax == Decimal("180.00")
    assert invoice.tax_rate is None
    assert invoice.warnings == []


def test_vat_at_two_rates_with_stated_bases_and_total() -> None:
    invoice = extract(
        ITEMS + "Subtotal 1000.00\nVAT 20% on 800.00  160.00\nVAT 5% on 200.00  10.00\n"
        "Total VAT 170.00\nTotal 1170.00 EUR\n"
    )
    assert [(t.rate, t.taxable_amount, t.amount) for t in invoice.taxes] == [
        (Decimal("20"), Decimal("800.00"), Decimal("160.00")),
        (Decimal("5"), Decimal("200.00"), Decimal("10.00")),
    ]
    assert (invoice.tax, invoice.total, invoice.warnings) == (Decimal("170.00"), Decimal("1170.00"), [])


def test_single_tax_fields_are_unchanged() -> None:
    invoice = extract(ITEMS + "Subtotal 1000.00\nVAT 20% 200.00\nTotal 1200.00 EUR\n")
    data = invoice.to_dict()
    assert (data["tax"], data["tax_rate_percent"]) == (200.0, 20.0)
    assert data["taxes"] == [
        {"label": "VAT", "rate_percent": 20.0, "taxable_amount": None, "amount": 200.0}
    ]


@pytest.mark.parametrize(
    ("totals", "warning"),
    [
        (
            "Subtotal 1000.00\nCGST 9% 90.00\nSGST 9% 80.00\nTotal 1170.00 INR\n",
            "SGST 80.00 does not match 9% of 1000.00 (90.00)",
        ),
        (
            "Subtotal 1000.00\nVAT 20% on 800.00 150.00\nVAT 5% on 200.00 10.00\nTotal 1160.00 EUR\n",
            "VAT 150.00 does not match 20% of 800.00 (160.00)",
        ),
        (
            "Subtotal 1000.00\nVAT 20% 160.00\nVAT 5% 10.00\nTotal VAT 175.00\nTotal 1175.00 EUR\n",
            "tax lines add up to 170.00, but the total tax is 175.00",
        ),
        (
            "Subtotal 1000.00\nVAT 20% 160.00\nVAT 5% 20.00\nTotal 1180.00 EUR\n",
            "the VAT lines imply a taxed amount of 1200.00, but the subtotal is 1000.00",
        ),
        (
            "Subtotal 1000.00\nVAT 20% 160.00\nVAT 5% 10.00\nTotal 1180.00 EUR\n",
            "totals do not add up: subtotal 1000.00 + tax 170.00 = 1170.00, but the total is 1180.00",
        ),
    ],
)
def test_taxes_that_do_not_reconcile(totals: str, warning: str) -> None:
    assert warnings_for(totals) == [warning]


def test_zero_rated_part_is_accepted() -> None:
    assert warnings_for("Subtotal 1000.00\nVAT 20% 160.00\nVAT 0% 0.00\nTotal 1160.00 EUR\n") == []


def test_summary_line_and_repeated_line_are_not_counted_twice() -> None:
    invoice = extract(
        ITEMS + "Subtotal 1000.00\nGST 18% 180.00\nCGST 9% 90.00\nSGST 9% 90.00\nCGST 9% 90.00\nTotal 1180.00 INR\n"
    )
    assert [t.label for t in invoice.taxes] == ["CGST", "SGST"]
    assert (invoice.tax, invoice.warnings) == (Decimal("180.00"), [])


def test_tax_lines_after_the_total_are_ignored() -> None:
    invoice = extract(ITEMS + "Subtotal 1000.00\nVAT 20% 200.00\nTotal 1200.00 EUR\nVAT in GBP 170.00\n")
    assert (invoice.tax, invoice.warnings) == (Decimal("200.00"), [])


def test_total_before_and_after_the_tax_lines() -> None:
    invoice = extract(ITEMS + "Total 1000.00\nCGST 9% 90.00\nSGST 9% 90.00\nTotal 1180.00 INR\n")
    assert (invoice.subtotal, invoice.total) == (Decimal("1000.00"), Decimal("1180.00"))
    assert invoice.warnings == []


def test_taxes_in_csv() -> None:
    invoice = extract(ITEMS + "Subtotal 1000.00\nCGST 9% 90.00\nSGST 9% 90.00\nTotal 1180.00 INR\n")
    row = next(csv.DictReader(io.StringIO(to_csv([invoice]))))
    assert (row["tax"], row["tax_rate_percent"]) == ("180.00", "")
    assert row["taxes"] == "CGST 9%: 90.00; SGST 9%: 90.00"


@pytest.mark.parametrize(
    "line",
    ["Tax Invoice No: 55", "VAT: GB 123 4567 89", "GST: 29ABCDE1234F1Z5", "Tax point 2026-12-01", "Tax return 9"],
)
def test_lines_about_tax_that_are_not_a_tax_amount(line: str) -> None:
    invoice = extract(f"{line}\nSubtotal 1000.00\nTotal 1000.00 EUR\n")
    assert invoice.tax is None and invoice.taxes == []


@pytest.mark.parametrize(
    "line",
    [
        "GST # 123456789", "GST # 123456789 RT0001", "Tax Identification Number: 12-3456789", "VAT Identification No. 123456789",
        "Tax Office 12", "Discount of 2% if paid within 10 days.", "Delivery within 14 days.", "Delivery 3-5 working days",
        "Total amount is payable within 14 days.", "Shipping times may vary by 3 days.", "Delivery may take up to 7",
    ],
)  # fmt: skip
def test_numbers_and_sentences_that_begin_like_totals(line: str) -> None:
    invoice = extract(f"{ITEMS}Subtotal 1000.00\nVAT 10% 100.00\nTotal 1100.00 EUR\n{line}\n")
    assert (invoice.tax, invoice.discount, invoice.shipping) == (Decimal("100.00"), None, None)
    assert (invoice.total, invoice.warnings) == (Decimal("1100.00"), [])


@pytest.mark.parametrize(
    "line",
    ["Shipping 15", "Delivery within 14 days   15.00", "Delivery (3-5 working days) 15.00", "Delivery if collected: 15",
     "Delivery is $15", "Delivery is 15"],
)  # fmt: skip
def test_an_amount_beside_a_duration_or_in_a_sentence_still_counts(line: str) -> None:
    invoice = extract(f"{ITEMS}Subtotal 1000.00\n{line}\nTotal 1015.00 EUR\n")
    assert (invoice.shipping, invoice.warnings) == (Decimal(15), [])
