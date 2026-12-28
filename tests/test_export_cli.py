from __future__ import annotations

import csv
import io
import json
from decimal import Decimal
from pathlib import Path

import pytest

from invoice_extractor import Invoice, LineItem, extract_invoice
from invoice_extractor.cli import main, process_path
from invoice_extractor.export import CSV_COLUMNS, to_csv, to_json
from invoice_extractor.reader import UnsupportedFile, collect_files, read_document, read_text_file


def test_batch_json_to_stdout(four_samples: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main([str(four_samples), "--format", "json"]) == 0
    captured = capsys.readouterr()
    data = json.loads(captured.out)
    assert [d["invoice_number"] for d in data] == ["INV-2041", "KC-2026-118", "MF-0057", "TL-88213"]
    assert data[0]["total"] == 1284.6
    assert data[0]["line_items"][0] == {
        "description": "A4 copier paper (box of 5)",
        "quantity": 20.0,
        "unit_price": 24.5,
        "amount": 490.0,
    }
    assert "4 invoice(s) processed, 1 with warnings" in captured.err
    assert "warning: tidewater-TL-88213.txt: totals do not add up" in captured.err


def test_csv_has_one_row_per_line_item(four_samples: Path, tmp_path: Path) -> None:
    out = tmp_path / "nested" / "invoices.csv"
    assert main([str(four_samples), "--format", "csv", "--out", str(out), "--quiet"]) == 0
    rows = list(csv.DictReader(io.StringIO(out.read_text(encoding="utf-8"))))
    assert len(rows) == 12
    assert list(rows[0]) == CSV_COLUMNS
    assert rows[0]["amount"] == "490.00" and rows[0]["total"] == "1284.60"
    assert rows[3]["vendor"] == "Kestrel Cloud Hosting GmbH"
    assert rows[5]["quantity"] == "2.5"
    assert rows[6]["quantity"] == "" and rows[6]["discount"] == "250.00"
    assert "totals do not add up" in rows[11]["warnings"]


def test_invoice_without_items_still_gets_a_csv_row() -> None:
    invoices = [extract_invoice("Invoice No: 7\nTotal 5.00 USD\n", source="bare.txt")]
    rows = list(csv.DictReader(io.StringIO(to_csv(invoices))))
    assert len(rows) == 1
    assert rows[0]["invoice_number"] == "7" and rows[0]["line_no"] == ""
    assert json.loads(to_json(invoices))[0]["line_items"] == []


def test_single_file_and_strict_mode(samples_dir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main([str(samples_dir / "brightleaf-INV-2041.txt"), "--strict"]) == 0
    capsys.readouterr()
    assert main([str(samples_dir / "tidewater-TL-88213.txt"), "--strict"]) == 1
    assert main([str(samples_dir / "tidewater-TL-88213.txt")]) == 0


def test_dayfirst_flag(samples_dir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main([str(samples_dir / "tidewater-TL-88213.txt"), "--dayfirst", "--quiet"])
    assert json.loads(capsys.readouterr().out)[0]["invoice_date"] == "2026-05-12"


def test_missing_path_and_empty_directory(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main([str(tmp_path / "nope")]) == 2
    assert "No such file or directory" in capsys.readouterr().err
    assert main([str(tmp_path)]) == 2
    assert "no invoices could be read" in capsys.readouterr().err


def test_unsupported_file_is_skipped_with_a_message(tmp_path: Path) -> None:
    (tmp_path / "scan.docx").write_bytes(b"not an invoice")
    with pytest.raises(UnsupportedFile):
        read_document(tmp_path / "scan.docx")
    invoices, skipped = process_path(tmp_path / "scan.docx")
    assert invoices == []
    assert skipped == ["scan.docx: skipped (unsupported file type: scan.docx)"]


def test_directory_listing_ignores_other_files(tmp_path: Path) -> None:
    for name in ("b.txt", "a.TXT", "notes.md", "c.pdf"):
        (tmp_path / name).write_text("x", encoding="utf-8")
    (tmp_path / "sub").mkdir()
    assert [p.name for p in collect_files(tmp_path)] == ["a.TXT", "b.txt", "c.pdf"]


def test_text_reader_handles_bom_and_cp1252(tmp_path: Path) -> None:
    bom = tmp_path / "bom.txt"
    bom.write_bytes(b"\xef\xbb\xbfTotal 5")
    assert read_text_file(bom) == "Total 5"
    legacy = tmp_path / "legacy.txt"
    legacy.write_bytes("Total \u00a35.00".encode("cp1252"))
    assert read_text_file(legacy) == "Total \u00a35.00"


def test_utf16_text_is_decoded(tmp_path: Path) -> None:
    path = tmp_path / "notepad.txt"
    path.write_bytes("Total \u20ac5.00".encode("utf-16"))
    assert read_text_file(path) == "Total \u20ac5.00"


def test_csv_neutralises_formulas_but_not_numbers() -> None:
    invoice = Invoice(
        source="@x.txt",
        vendor='=HYPERLINK("http://example.com")',
        customer="+1",
        line_items=[LineItem("-2+3", Decimal("-5.00"))],
    )
    row = next(csv.DictReader(io.StringIO(to_csv([invoice]))))
    assert row["vendor"] == "'=HYPERLINK(\"http://example.com\")"
    assert (row["source"], row["customer"], row["description"]) == ("'@x.txt", "'+1", "'-2+3")
    assert row["amount"] == "-5.00"
    assert json.loads(to_json([invoice]))[0]["customer"] == "+1"


def test_json_amounts_do_not_pick_up_rounding_noise() -> None:
    invoice = Invoice(total=Decimal("0.1") + Decimal("0.2"), subtotal=Decimal("9999999999.99"))
    data = to_json([invoice])
    assert '"total": 0.3,' in data and '"subtotal": 9999999999.99,' in data


def test_unreadable_file_does_not_stop_the_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in ("a.txt", "locked.txt", "z.txt"):
        (tmp_path / name).write_text("Invoice No: 1\nTotal 5.00 EUR\n", encoding="utf-8")
    original = Path.read_bytes

    def read_bytes(self: Path) -> bytes:
        if self.name == "locked.txt":
            raise PermissionError(13, "Permission denied")
        return original(self)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    assert main([str(tmp_path)]) == 0
    captured = capsys.readouterr()
    assert [invoice["source"] for invoice in json.loads(captured.out)] == ["a.txt", "z.txt"]
    assert "locked.txt: skipped (cannot read file: Permission denied)" in captured.err
    assert "2 invoice(s) processed, 2 with warnings, 1 file(s) skipped" in captured.err
    assert main([str(tmp_path), "--strict"]) == 1


def test_empty_file_is_named_as_such(tmp_path: Path) -> None:
    (tmp_path / "empty.txt").write_bytes(b"")
    invoices, _ = process_path(tmp_path)
    assert invoices[0].warnings[0] == "the file contains no text"


def test_out_never_overwrites_an_input(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    source = tmp_path / "a.txt"
    source.write_text("Total 5.00 EUR\n", encoding="utf-8")
    assert main([str(tmp_path), "--out", str(source)]) == 2
    assert "is one of the input files" in capsys.readouterr().err
    assert source.read_text(encoding="utf-8") == "Total 5.00 EUR\n"


def test_unwritable_out_is_an_error_message(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "a.txt").write_text("Total 5.00 EUR\n", encoding="utf-8")
    assert main([str(tmp_path / "a.txt"), "--out", str(tmp_path)]) == 2
    assert "cannot write" in capsys.readouterr().err


def test_runs_as_a_module_and_reports_one_version() -> None:
    import subprocess
    import sys
    from importlib.metadata import version

    import invoice_extractor

    result = subprocess.run(
        [sys.executable, "-m", "invoice_extractor", "--version"], capture_output=True, text=True, check=True
    )
    assert result.stdout.strip() == f"invoice-extract {invoice_extractor.__version__}"
    assert version("invoice-extractor") == invoice_extractor.__version__
