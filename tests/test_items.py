"""Item tables: wrapped rows, pipes, extra columns and doubtful rows."""

from __future__ import annotations

import csv
import io
from decimal import Decimal

import pytest

from invoice_extractor import extract_invoice
from invoice_extractor.export import to_csv

from .conftest import TODAY
from .helpers import extract, rows

HEADER = "Description                 Qty   Unit Price   Amount\n"


def test_wrapped_descriptions() -> None:
    invoice = extract(
        HEADER + "Ergonomic chair               1       100.00   100.00\n"
        "  with lumbar support\n"
        "Long first line of\n"
        "  desk item                   1        50.00    50.00\n"
        "Desk mat\n"
        "                              1         2.00     2.00\n"
        "Total 152.00 EUR\n"
    )
    assert [row[0] for row in rows(invoice)] == [
        "Ergonomic chair with lumbar support",
        "Long first line of desk item",
        "Desk mat",
    ]
    assert invoice.warnings == []


def test_wrapped_line_ending_in_a_number_is_not_an_item() -> None:
    invoice = extract(HEADER + "Router      1     5.00    5.00\n  serial 4711\nTotal 5.00 EUR\n")
    assert rows(invoice) == [("Router serial 4711", "1", "5.00", "5.00")]
    assert invoice.warnings == []


def test_unindented_continuation_is_joined_with_a_warning() -> None:
    invoice = extract(HEADER + "Chair     1     5.00    5.00\nBlack\nTotal 5.00 EUR\n")
    assert rows(invoice)[0][0] == "Chair Black"
    assert invoice.warnings == ["line 1: 'Black' was read as a continuation of the description"]


def test_text_that_could_belong_to_either_row_is_reported() -> None:
    invoice = extract(
        HEADER + "Bolt     1     1.00    1.00\nStainless\nMouse mat\n       1     2.00    2.00\nTotal 3.00 EUR\n"
    )
    assert invoice.warnings == [
        "line 2: 'Stainless' was read as the start of the description, but could belong to line 1"
    ]


def test_pipe_table_with_extra_columns_and_wrapped_row() -> None:
    invoice = extract(
        "| SKU | Description | Qty | Unit price | VAT % | Discount | Amount |\n"
        "|:----|-------------|----:|-----------:|------:|---------:|-------:|\n"
        "| A-1 | Desk chair, black | 2 | 100.00 | 20 | 10.00 | 190.00 |\n"
        "|     | with arm rests | | | | | |\n"
        "| A-2 | Lamp | 1 | 10.00 | 5% | - | 10.00 |\n"
        "| | | | | | Subtotal | 200.00 |\n"
        "| | | | | | VAT 20% | 38.00 |\n"
        "| | | | | | VAT 5% | 0.50 |\n"
        "| | | | | | Total | 238.50 EUR |\n"
    )
    first, second = invoice.line_items
    assert (first.sku, first.description) == ("A-1", "Desk chair, black with arm rests")
    assert (first.discount, first.tax_rate, first.amount) == (Decimal("10.00"), Decimal("20"), Decimal("190.00"))
    assert (second.sku, second.discount, second.tax_rate) == ("A-2", None, Decimal("5"))
    assert (invoice.subtotal, invoice.tax, invoice.total) == (
        Decimal("200.00"),
        Decimal("38.50"),
        Decimal("238.50"),
    )
    assert invoice.warnings == []


def test_broken_pipe_rows_are_reported_not_merged() -> None:
    invoice = extract(
        "Description | Qty | Price | Amount\n"
        "Widget | 2 | 5.00 | 10.00\n"
        "Gadget | 3 | 15.00\n"
        "Nut | two | 5.00 | 10.00\n"
        "Total | | | 10.00 EUR\n"
    )
    assert rows(invoice) == [("Widget", "2", "5.00", "10.00")]
    assert invoice.warnings == [
        "could not parse item row: 'Gadget | 3 | 15.00'",
        "could not parse item row: 'Nut | two | 5.00 | 10.00'",
    ]


@pytest.mark.parametrize("gap", ["   ", "\t", " "])
def test_sku_and_discount_columns(gap: str) -> None:
    table = [
        ["SKU", "Description", "Qty", "Unit Price", "Disc %", "Amount"],
        ["A-1", "Widget large", "2", "10.00", "10%", "18.00"],
        ["A-2", "Widget small", "1", "5.00", "0%", "5.00"],
    ]
    invoice = extract("\n".join(gap.join(row) for row in table) + "\nTotal 23.00 EUR\n")
    assert rows(invoice) == [("Widget large", "2", "10.00", "18.00"), ("Widget small", "1", "5.00", "5.00")]
    assert [(item.sku, item.discount_rate) for item in invoice.line_items] == [
        ("A-1", Decimal("10")),
        ("A-2", Decimal("0")),
    ]
    assert invoice.warnings == []


def test_empty_cell_is_fine_when_the_row_adds_up_and_reported_when_not() -> None:
    invoice = extract(
        "SKU    Description     Qty  Unit Price  Discount  Amount\n"
        "A-1    Widget          2    10.00       5.00      15.00\n"
        "A-2    Gadget          2    10.00                 20.00\n"
        "A-3    Mystery         2    10.00                 99.00\n"
        "Total 134.00 EUR\n"
    )
    assert [(item.sku, str(item.amount)) for item in invoice.line_items] == [
        ("A-1", "15.00"),
        ("A-2", "20.00"),
        ("A-3", "99.00"),
    ]
    assert rows(invoice)[1] == ("Gadget", "2", "10.00", "20.00")
    assert len(invoice.warnings) == 1
    assert "'A-3    Mystery" in invoice.warnings[0]
    assert "does not match the table columns" in invoice.warnings[0]


def test_net_and_gross_columns_and_tax_inclusive_amounts() -> None:
    both = extract(
        "Description  Qty  Unit Price  Net amount  VAT %  VAT   Gross amount\n"
        "Widget       2    10.00       20.00       20%    4.00  24.00\n"
        "Subtotal 20.00\nVAT 20% 4.00\nTotal 24.00 EUR\n"
    )
    assert (both.line_items[0].amount, both.line_items[0].tax) == (Decimal("20.00"), Decimal("4.00"))
    gross_only = extract(
        "Description  Qty  Unit Price  VAT   Total\nWidget       2    10.00       20%   24.00\n"
        "Subtotal 20.00\nVAT 20% 4.00\nTotal 24.00 EUR\n"
    )
    assert gross_only.line_items[0].amount == Decimal("24.00")
    assert both.warnings == gross_only.warnings == []


def test_bare_number_in_a_tax_column_is_not_guessed() -> None:
    invoice = extract(
        "Description  Qty  Unit Price  VAT  Amount\nWidget       2    10.00       20   20.00\nTotal 20.00 EUR\n"
    )
    item = invoice.line_items[0]
    assert (item.tax, item.tax_rate) == (None, None)
    assert len(invoice.warnings) == 1 and "could be a rate or an amount" in invoice.warnings[0]


def test_unknown_column_is_reported() -> None:
    invoice = extract(
        "Description  Warranty  Qty  Unit Price  Amount\nWidget       2 years   2    10.00       20.00\nTotal 20.00 EUR\n"
    )
    assert rows(invoice) == [("Widget", "2", "10.00", "20.00")]
    assert invoice.warnings == ["item table column(s) not recognised and ignored: 'Warranty'"]


def test_row_discount_that_does_not_add_up() -> None:
    invoice = extract(
        "Description  Qty  Unit Price  Discount  Amount\nWidget       2    10.00       5.00      18.00\nTotal 18.00 EUR\n"
    )
    assert invoice.warnings == ["line 1: 2 x 10.00 - discount 5.00 = 15.00, but the amount is 18.00"]


def test_optional_columns_are_exported_only_when_present() -> None:
    plain = extract(HEADER + "Widget    2    10.00    20.00\nTotal 20.00 EUR\n")
    assert set(plain.to_dict()["line_items"][0]) == {"description", "quantity", "unit_price", "amount"}
    extra = extract(
        "SKU   Description   Qty   Unit Price   Disc %   Amount\nA-1   Widget   2   10.00   10%   18.00\nTotal 18.00 EUR\n"
    )
    assert extra.to_dict()["line_items"][0]["discount_rate_percent"] == 10.0
    row = next(csv.DictReader(io.StringIO(to_csv([extra]))))
    assert (row["sku"], row["line_discount_percent"], row["line_tax"]) == ("A-1", "10", "")


def test_items_that_start_like_a_totals_line() -> None:
    names = ["Delivery van hire", "Tax advice", "Note pads", "Bank charges", "Discount cards"]
    body = "".join(f"{name}    2    5.00    10.00\n" for name in names)
    invoice = extract(HEADER + body + "Subtotal 50.00\nTotal 50.00 EUR\n")
    assert [row[0] for row in rows(invoice)] == names
    assert (invoice.shipping, invoice.tax, invoice.discount, invoice.warnings) == (None, None, None, [])


def test_repeated_header_and_sentence_that_looks_like_one() -> None:
    invoice = extract(
        "Description of the services and total amount follow\n"
        + HEADER + "Widget    2    5.00    10.00\n" + HEADER + "Gadget    1    5.00    5.00\nTotal 15.00 EUR\n"
    )  # fmt: skip
    assert [row[0] for row in rows(invoice)] == ["Widget", "Gadget"]
    assert invoice.warnings == []


# --- codes in the tax column, and values that do not fit their column ------------------


def _rows(table: str) -> tuple[list[tuple[str, object, object, object]], list[str]]:
    invoice = extract_invoice(f"Acme Ltd\nInvoice No: 1\nDate: 2026-12-01\n\n{table}", today=TODAY)
    rows: list[tuple[str, object, object, object]] = [
        (item.description, item.quantity, item.unit_price, item.amount) for item in invoice.line_items
    ]
    return rows, invoice.warnings


def _narrow(table: str) -> str:
    """Return ``table`` with single spaces, as the text of a PDF has it."""
    return "\n".join(" ".join(line.split()) for line in table.split("\n"))


@pytest.mark.parametrize("narrow", [False, True])
@pytest.mark.parametrize(
    ("header", "first", "second"),
    [("VAT", "T1", "T0"), ("VAT", "S", "Z"), ("Tax", "Y", "N"), ("Tax", "GST", "FRE"), ("VAT", "20%", "Exempt"),
     ("VAT", "20%", "No VAT"), ("VAT", "Standard", "Zero rated"), ("VAT", "O/S", "N/A"), ("VAT %", "S", "E"),
     ("VAT Code", "S", "Z"), ("VAT Code", "1", "2")],
)  # fmt: skip
def test_a_code_in_the_tax_column(header: str, first: str, second: str, narrow: bool) -> None:
    table = (
        f"Description        Qty   Unit Price   {header:<13}Amount\n"
        f"Bolt M8            100   \u00a30.20        {first:<13}\u00a320.00\n"
        f"Book               2     \u00a35.00        {second:<13}\u00a310.00\nTotal \u00a330.00\n"
    )
    rows, warnings = _rows(_narrow(table) if narrow else table)
    assert rows == [
        ("Bolt M8", Decimal(100), Decimal("0.20"), Decimal("20.00")),
        ("Book", Decimal(2), Decimal("5.00"), Decimal("10.00")),
    ]
    assert warnings == []


@pytest.mark.parametrize("narrow", [False, True])
def test_units_behind_the_quantity_and_the_price(narrow: bool) -> None:
    table = (
        "Description        Qty      Unit Price        Amount\nFlour              10 kg    \u00a32.00/kg          \u00a320.00\n"
        "Crane hire         2 wks    \u00a350.00 per week   \u00a3100.00\nHook               3        \u00a31.00 each        \u00a33.00\n"
        "Total \u00a3123.00\n"
    )
    rows, warnings = _rows(_narrow(table) if narrow else table)
    assert [row[:2] for row in rows] == [("Flour", 10), ("Crane hire", 2), ("Hook", 3)]
    assert warnings == []


def test_a_unit_column_in_a_table_without_alignment() -> None:
    table = "Description Qty Unit Rate Amount\nCement 53 grade 20 bag 350 7,000\nRiver sand 2 ton 1,500 3,000\nTotal Rs. 10,000\n"
    assert _rows(table)[0] == [("Cement 53 grade", 20, 350, 7000), ("River sand", 2, 1500, 3000)]


@pytest.mark.parametrize("narrow", [False, True])
@pytest.mark.parametrize(
    "row",
    ["Flour              10 bags   \u00a32.00/kg     \u00a350.00", "Screws             500       \u00a32.00/100    \u00a310.00",
     "Bolt M8            100       \u00a30.25 T1      \u00a320.00"],
)  # fmt: skip
def test_values_left_in_the_description_are_reported(row: str, narrow: bool) -> None:
    table = f"Description        Qty       Unit Price   Amount\n{row}\nTotal \u00a350.00\n"
    rows, warnings = _rows(_narrow(table) if narrow else table)
    assert rows[0][1:3] == (None, None)
    assert any("does not match the table columns; only the description and the amount" in warning for warning in warnings)


@pytest.mark.parametrize(
    "description",
    ["Goodwill credit", "Goodwill credit 2026", "Call-out 3 hours", "Room 12 deep clean", "Hosting 1 Nov to 30 Nov 2026",
     "Hosting 01/12/2026 - 31/12/2026", "Filing fee UK"],
)  # fmt: skip
def test_numbers_of_a_description_are_not_reported(description: str) -> None:
    table = (
        "Description                         Qty   Unit Price   VAT    Amount\n"
        "Bolt M8                             100   \u00a30.20        S      \u00a320.00\n"
        f"{description:<61}\u00a35.00\nTotal \u00a325.00\n"
    )
    rows, warnings = _rows(table)
    assert rows[1] == (description, None, None, Decimal("5.00"))
    assert warnings == []


def test_a_code_without_a_number_before_it_stays_in_the_description() -> None:
    rows, _ = _rows("Description         VAT    Amount\nFiling fee UK              \u00a310.00\nAdvice              20%    \u00a320.00\n")
    assert [row[0] for row in rows] == ["Filing fee UK", "Advice"]
