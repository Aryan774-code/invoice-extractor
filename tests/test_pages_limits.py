"""Tables that run over several pages, and the limits that keep odd input fast."""

from __future__ import annotations

import time
from decimal import Decimal
from pathlib import Path

import pytest

from invoice_extractor import extract_invoice
from invoice_extractor.cli import main, process_path
from invoice_extractor.export import to_csv
from invoice_extractor.extract import MAX_LINE_LENGTH
from invoice_extractor.models import Invoice, LineItem
from invoice_extractor.reader import FileTooLarge, read_document, read_pdf

from .conftest import TODAY, build_pdf
from .helpers import HEAD, extract, rows

PAGE_ONE = [
    "Tidewater Logistics Inc.",
    "Invoice No: TL-90002",
    "Invoice Date: 2026-12-10",
    "",
    "Description                 Qty   Unit Price    Amount",
    "Pallet freight, zone A        2      $150.00   $300.00",
    "Fuel surcharge (flat)         1       $20.00    $20.00",
    "",
    "Tidewater Logistics Inc. - Registered office: 500 Dockside Avenue",
    "Page 1 of 2",
]
PAGE_TWO = [
    "Tidewater Logistics Inc.                    Invoice TL-90002",
    "Description                 Qty   Unit Price    Amount",
    "Customs paperwork             3       $10.00    $30.00",
    "Storage, week 50              1       $50.00    $50.00",
    "",
    "Subtotal                                       $400.00",
    "Sales Tax (5%)                                  $20.00",
    "Total                                          $420.00",
    "Page 2 of 2",
]
ALL_ROWS = [
    ("Pallet freight, zone A", "2", "150.00", "300.00"),
    ("Fuel surcharge (flat)", "1", "20.00", "20.00"),
    ("Customs paperwork", "3", "10.00", "30.00"),
    ("Storage, week 50", "1", "50.00", "50.00"),
]


@pytest.mark.parametrize("page_break", ["\f", "\n", "\n\n\n"])
def test_table_continues_under_a_repeated_header(page_break: str) -> None:
    text = "\n".join(PAGE_ONE) + page_break + "\n".join(PAGE_TWO) + "\n"
    invoice = extract_invoice(text, today=TODAY)
    assert rows(invoice) == ALL_ROWS
    assert (invoice.subtotal, invoice.tax, invoice.total) == (Decimal("400.00"), Decimal("20.00"), Decimal("420.00"))
    assert invoice.warnings == []


def test_two_page_pdf_yields_every_row(tmp_path: Path) -> None:
    pytest.importorskip("pdfplumber")
    path = tmp_path / "two-pages.pdf"
    path.write_bytes(build_pdf([PAGE_ONE, PAGE_TWO]))
    text = read_pdf(path)
    assert text.count("\f") == 1
    invoice = extract_invoice(text, source=path.name, today=TODAY)
    assert rows(invoice) == ALL_ROWS
    assert (invoice.invoice_number, invoice.total, invoice.warnings) == ("TL-90002", Decimal("420.00"), [])


def test_a_footer_that_looks_like_the_end_of_the_table_does_not_lose_rows() -> None:
    """Before, "Thank you ..." and "Payment ..." ended the table on page one."""
    footer = [
        "Subtotal carried forward                       $320.00",
        "Thank you for your business",
        "Payment terms: 30 days",
        "Continued on next page",
    ]
    text = "\n".join(PAGE_ONE[:7] + footer) + "\f" + "\n".join(PAGE_TWO) + "\n"
    invoice = extract_invoice(text, today=TODAY)
    assert rows(invoice) == ALL_ROWS
    assert invoice.subtotal == Decimal("400.00")  # not the page subtotal
    assert invoice.warnings == []


def test_three_pages_and_a_wrapped_description_before_the_footer() -> None:
    header = "Description                 Qty   Unit Price    Amount"
    text = (
        HEAD
        + f"{header}\nWidget                        1       $10.00    $10.00\n"
        + "  with a long description\n\nPage 1 of 3\n\f"
        + f"{header}\nGadget                        1       $20.00    $20.00\n\nPage 2 of 3\n\f"
        + f"{header}\nGizmo                         1       $30.00    $30.00\nTotal  $60.00\n"
    )
    invoice = extract_invoice(text, today=TODAY)
    assert [item.description for item in invoice.line_items] == ["Widget with a long description", "Gadget", "Gizmo"]
    assert invoice.warnings == []


def test_text_between_rows_is_not_taken_for_a_footer() -> None:
    """Only lines between the last row of a page and the repeated header are dropped."""
    header = "Description   Qty   Unit Price   Amount"
    text = HEAD + f"{header}\nWidget  1  5.00  5.00\n\nSomething odd here\nGadget  1  6.00  6.00\n\n{header}\nGizmo  1  7.00  7.00\nTotal  18.00 USD\n"
    invoice = extract_invoice(text, today=TODAY)
    assert [item.description for item in invoice.line_items] == ["Widget", "Gadget", "Gizmo"]
    assert invoice.warnings == ["could not parse item row: 'Something odd here'"]


# --- speed and size ---------------------------------------------------------------


def _padded(size: int) -> str:
    row = "Widget" + " " * 199 + "x " + " " * 190 + "2" + " " * 190 + "5.00" + " " * 190 + "10.00" + " " * 220
    count = size // (len(row) * 7 // 2) + 1
    lines = [(row * 6 if number % 2 else row) + "\n" for number in range(count)]
    return HEAD + "Description  Qty  Unit Price  Amount\n" + "".join(lines) + "Total  $5.00\n"


def test_one_megabyte_of_padded_lines_is_fast(tmp_path: Path) -> None:
    text = _padded(1_000_000)
    assert len(text) >= 1_000_000
    path = tmp_path / "padded.txt"
    path.write_text(text, encoding="utf-8")

    started = time.perf_counter()
    invoices, skipped = process_path(path)
    elapsed = time.perf_counter() - started

    assert skipped == [] and len(invoices) == 1
    assert elapsed < 2.0, f"took {elapsed:.2f} s"
    assert invoices[0].total == Decimal("5.00")


@pytest.mark.parametrize("filler", [" ", "\t", "x ", "1 234 567 ", "\f"])
def test_other_megabyte_inputs_finish(filler: str) -> None:
    started = time.perf_counter()
    extract_invoice(HEAD + "Description  Qty  Unit Price  Amount\n" + filler * (300_000 // len(filler)), today=TODAY)
    assert time.perf_counter() - started < 15.0  # a smoke test: it must not hang


@pytest.mark.parametrize("blank", ["\n", " \n", "\t\n", "\r\n"])
def test_many_blank_lines_are_fast(blank: str) -> None:
    """Before, every blank line was searched again from each blank line above it."""
    started = time.perf_counter()
    invoice = extract_invoice(HEAD + blank * 20_000 + "Total  3 244,56\n", today=TODAY)
    assert time.perf_counter() - started < 3.0
    assert invoice.total == Decimal("3244.56")


def test_long_lines_are_cut_with_a_warning() -> None:
    invoice = extract("Description  Amount\nWidget  $5.00\nTotal  $5.00\n" + "note " * 400 + "\n")
    assert invoice.total == Decimal("5.00")
    assert invoice.warnings == [f"lines longer than {MAX_LINE_LENGTH} characters were cut; 1000 character(s) were not read"]


def test_many_space_separated_digits_stop_being_tried_as_thousands() -> None:
    body = "".join(f"Part {number}  1 234 567 1 234 567 1 234 567 1 234 567.00\n" for number in range(350))
    invoice = extract("Description  Qty  Unit Price  Amount\n" + body + "Total 5.00\n")
    assert sum("no longer tried as a thousands separator" in warning for warning in invoice.warnings) == 1


def test_oversized_text_file_is_skipped_with_a_message(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    good = HEAD + "Description  Amount\nWidget  $10.00\nTotal  $10.00\n"
    (tmp_path / "big.txt").write_text(good + " " * 3000, encoding="utf-8")
    (tmp_path / "good.txt").write_text(good, encoding="utf-8")

    with pytest.raises(FileTooLarge, match=r"the file is [\d,]+ bytes; the limit is 2,000 bytes"):
        read_document(tmp_path / "big.txt", max_bytes=2000)
    assert read_document(tmp_path / "big.txt", max_bytes=0).startswith("Acme Ltd")

    assert main([str(tmp_path), "--max-bytes", "2000", "--quiet"]) == 0
    captured = capsys.readouterr()
    assert '"source": "good.txt"' in captured.out and "big.txt" not in captured.out
    assert "invoice-extract: big.txt: skipped (the file is" in captured.err
    assert main([str(tmp_path), "--max-bytes", "2000", "--strict", "--quiet"]) == 1


def test_default_limit_is_two_megabytes(tmp_path: Path) -> None:
    path = tmp_path / "huge.txt"
    path.write_bytes(b" " * 2_000_001)
    invoices, skipped = process_path(path)
    assert invoices == []
    assert skipped == ["huge.txt: skipped (the file is 2,000,001 bytes; the limit is 2,000,000 bytes)"]


def test_pdf_text_over_the_limit_is_skipped(tmp_path: Path) -> None:
    pytest.importorskip("pdfplumber")
    path = tmp_path / "invoice.pdf"
    path.write_bytes(build_pdf([PAGE_ONE, PAGE_TWO]))
    with pytest.raises(FileTooLarge, match="its text is"):
        read_document(path, max_bytes=100)
    with pytest.raises(FileTooLarge, match="the file is"):
        read_document(path, max_bytes=10)


@pytest.mark.parametrize("value", ["-1", "many"])
def test_bad_max_bytes_is_a_usage_error(value: str, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as raised:
        main(["x.txt", "--max-bytes", value])
    assert raised.value.code == 2
    assert "is not a number of bytes" in capsys.readouterr().err


# --- CSV formulas -------------------------------------------------------------------


@pytest.mark.parametrize("value", [" =1+1", "\u00a0=HYPERLINK(1)", "  +1", " \t-2+3", "\n@SUM(A1)", " \r=1"])
def test_formula_after_leading_whitespace_is_quoted(value: str) -> None:
    invoice = Invoice(source="s", vendor=value, line_items=[LineItem(value, Decimal(1))])
    import csv
    import io

    row = next(csv.DictReader(io.StringIO(to_csv([invoice]))))
    assert row["vendor"] == "'" + value
    assert row["description"] == "'" + value
    assert row["amount"] == "1"


def test_plain_text_and_numbers_are_not_quoted() -> None:
    invoice = Invoice(vendor="  Acme Ltd", total=Decimal("-5.00"), line_items=[LineItem("a - b", Decimal("-5.00"))])
    lines = to_csv([invoice]).splitlines()
    assert ",  Acme Ltd," in lines[1] and ",-5.00," in lines[1] and "'" not in lines[1]
