"""Item tables: wrapped rows, pipes, extra columns and doubtful rows."""

from __future__ import annotations

import csv
import io
from decimal import Decimal

import pytest

from invoice_extractor.export import to_csv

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
