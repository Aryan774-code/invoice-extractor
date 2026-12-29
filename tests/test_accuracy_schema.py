"""Measured accuracy over the bundled samples, and the published JSON Schema."""

from __future__ import annotations

import importlib.util
import json
import re
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from invoice_extractor import extract_invoice
from invoice_extractor.cli import main, process_path
from invoice_extractor.schema import invoice_schema, schema_json

from .helpers import extract

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "measure_accuracy.py"


def _load_script() -> Any:
    spec = importlib.util.spec_from_file_location("measure_accuracy", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    import sys

    sys.modules[spec.name] = module  # dataclasses look their module up while it is being built
    spec.loader.exec_module(module)
    return module


accuracy = _load_script()


def test_every_sample_has_an_expected_answer_and_the_other_way_round() -> None:
    for folder, expected_dir, least in (
        (accuracy.INVOICES, accuracy.EXPECTED, 30),
        (accuracy.HOLDOUT_INVOICES, accuracy.HOLDOUT_EXPECTED, 8),
        (accuracy.HOLDOUT2_INVOICES, accuracy.HOLDOUT2_EXPECTED, 20),
    ):
        invoices = {path.stem for path in folder.glob("*.txt")}
        expected = {path.stem for path in expected_dir.glob("*.json")}
        assert invoices == expected and len(invoices) >= least
        for path in expected_dir.glob("*.json"):
            assert set(json.loads(path.read_text(encoding="utf-8"))) == set(accuracy.FIELDS), path.name


def test_the_main_set_covers_the_formats_it_claims() -> None:
    expected = [json.loads(path.read_text(encoding="utf-8")) for path in accuracy.EXPECTED.glob("*.json")]
    texts = [path.read_text(encoding="utf-8") for path in accuracy.INVOICES.glob("*.txt")]
    currencies = {entry["currency"] for entry in expected}
    assert {"USD", "EUR", "GBP", "INR", "CHF", "JPY", "KRW", "VND", "CAD", "AUD", "NOK", "PLN"} <= currencies
    assert sum(entry["document_type"] == "credit_note" for entry in expected) >= 4
    assert sum(len(entry["taxes"]) > 1 for entry in expected) >= 6
    assert sum(entry["discount"] is not None for entry in expected) >= 5
    assert sum(entry["rounding"] is not None for entry in expected) >= 4
    assert sum("\f" in text or "Page 1 of" in text for text in texts) >= 3  # tables over several pages


def test_accuracy_over_the_bundled_samples(capsys: pytest.CaptureFixture[str]) -> None:
    report = accuracy.measure()
    with capsys.disabled():
        print("\n" + report.to_text(), end="")

    assert report.total == len(report.samples) * len(accuracy.FIELDS)
    # A regression in any field of any sample of the main set shows up here.
    assert {sample: fields for sample, fields in report.wrong.items() if fields} == {}, report.to_text()


def test_accuracy_over_the_held_out_samples() -> None:
    """The held-out set is not fixed towards: its wrong fields are pinned, not repaired."""
    report = accuracy.measure(accuracy.HOLDOUT_INVOICES, accuracy.HOLDOUT_EXPECTED, "held-out")
    assert {sample: fields for sample, fields in report.wrong.items() if fields} == {
        "juniper-slate-JS-1042.txt": ["discount"],
        "kitayama-KP-26-0388.txt": ["tax", "taxes"],
        "wrenfield-WS-30418.txt": ["line_items"],
    }, report.to_text()


def test_second_held_out_set_first_score_and_now() -> None:
    """Its first score is a recorded fact; since the fixes it led to, it is a regression set."""
    first = json.loads((accuracy.HOLDOUT2_EXPECTED.parent / "first-score-0.3.0.json").read_text(encoding="utf-8"))
    assert (first["fields_correct"], first["fields_total"], first["samples_fully_correct"]) == (297, 300, 18)
    assert first["wrong"] == {
        "fjordline-FL-20261187.txt": ["currency", "total"],
        "lindenhof-GS-2026-0077.txt": ["currency"],
    }
    report = accuracy.measure(accuracy.HOLDOUT2_INVOICES, accuracy.HOLDOUT2_EXPECTED, "second held-out")
    assert len(report.samples) == first["samples"] == 20
    assert {sample: fields for sample, fields in report.wrong.items() if fields} == {}, report.to_text()
    assert accuracy.main(["--holdout2"]) == 0
    for name in ("README.md", "docs/accuracy.md"):
        text = " ".join((ROOT / name).read_text(encoding="utf-8").split())
        assert "297 of 300 (99.0%)" in text and "18 of 20" in text, name
        assert f"{report.correct} of {report.total} (100.0%)" in text and "20 of 20" in text, name
        assert "not independent" in text, name


def test_documents_state_the_measured_numbers() -> None:
    main_set = accuracy.measure()
    held_out = accuracy.measure(accuracy.HOLDOUT_INVOICES, accuracy.HOLDOUT_EXPECTED, "held-out")
    for name in ("README.md", "docs/accuracy.md"):
        text = " ".join((ROOT / name).read_text(encoding="utf-8").split())
        for report in (main_set, held_out):
            share = f"{100 * report.correct / report.total:.1f}%"
            assert f"{report.correct} of {report.total} ({share})" in text, name
            assert f"{report.fully_correct} of {len(report.samples)}" in text, name
        assert "synthetic" in text and "written alongside the tool" in text, name
        assert not re.search(r"accuracy has not been measured", text, re.IGNORECASE)
    page = (ROOT / "docs" / "accuracy.md").read_text(encoding="utf-8")
    for field_name, right in main_set.per_field.items():
        held = held_out.per_field[field_name]
        row = re.search(rf"^\| `{field_name}` \|.*$", page, re.MULTILINE)
        assert row is not None, field_name
        assert row[0].endswith(f"| {right}/{len(main_set.samples)} | {held}/{len(held_out.samples)} |"), row[0]


def test_comparison_is_strict_about_values() -> None:
    expected = json.loads((accuracy.EXPECTED / "brightleaf-INV-2041.json").read_text(encoding="utf-8"))
    actual = dict(expected, total=1284.61, vendor="Brightleaf  office supplies ltd.")
    assert not accuracy.field_matches("total", expected, actual)
    assert accuracy.field_matches("vendor", expected, actual)  # case and spacing are not errors
    shorter = dict(expected, line_items=expected["line_items"][:-1])
    assert not accuracy.field_matches("line_items", expected, shorter)
    assert accuracy.main(["--json"]) == 0
    assert accuracy.main(["--holdout"]) == 0


# --- schema -------------------------------------------------------------------------


def _check(value: Any, schema: dict[str, Any], root: dict[str, Any], where: str = "$") -> None:
    """A small validator for the part of JSON Schema that the published schema uses."""
    if "$ref" in schema:
        schema = root["$defs"][schema["$ref"].rsplit("/", 1)[1]]
    types = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
    kinds = {"string": str, "number": (int, float), "integer": int, "boolean": bool, "null": type(None)}
    kinds |= {"array": list, "object": dict}
    assert any(isinstance(value, kinds[name]) for name in types), f"{where}: {value!r} is not {types}"
    if "minimum" in schema and not isinstance(value, bool):
        assert value >= schema["minimum"], where
    assert not (isinstance(value, bool) and "boolean" not in types), f"{where}: {value!r} is not {types}"
    if "enum" in schema:
        assert value in schema["enum"], where
    if isinstance(value, str) and "pattern" in schema:
        assert re.search(schema["pattern"], value), where
    if isinstance(value, str) and schema.get("format") == "date":
        date.fromisoformat(value)
    if isinstance(value, list):
        for index, entry in enumerate(value):
            _check(entry, schema["items"], root, f"{where}[{index}]")
    if isinstance(value, dict):
        assert set(schema["required"]) <= set(value), f"{where}: missing {set(schema['required']) - set(value)}"
        assert set(value) <= set(schema["properties"]), f"{where}: extra {set(value) - set(schema['properties'])}"
        for key, entry in value.items():
            _check(entry, schema["properties"][key], root, f"{where}.{key}")


def test_published_schema_file_is_up_to_date(capsys: pytest.CaptureFixture[str]) -> None:
    published = (ROOT / "schema" / "invoice.schema.json").read_text(encoding="utf-8")
    assert published == schema_json(), "run: invoice-extract --schema > schema/invoice.schema.json"
    assert main(["--schema"]) == 0
    assert capsys.readouterr().out == published


def test_every_sample_output_fits_the_schema() -> None:
    schema = invoice_schema()
    invoices, skipped = process_path(accuracy.INVOICES)
    assert skipped == [] and len(invoices) >= 30
    for invoice in invoices:
        _check(invoice.to_dict(), schema, schema)
    assert json.loads(json.dumps(schema)) == schema


def test_schema_covers_optional_item_columns_and_rejects_unknown_keys() -> None:
    schema = invoice_schema()
    invoice = extract(
        "SKU   Description   Qty   Unit Price   Disc %   VAT %   Amount\n"
        "A-1   Widget          2        10.00       10      20    21.60\nTotal 21.60 EUR\n"
    )
    data = invoice.to_dict()
    assert {"sku", "discount_rate_percent", "tax_rate_percent"} <= set(data["line_items"][0])
    _check(data, schema, schema)
    _check(extract_invoice("").to_dict(), schema, schema)
    with pytest.raises(AssertionError, match="extra"):
        _check({**data, "surprise": 1}, schema, schema)
    with pytest.raises(AssertionError, match="is not"):
        _check({**data, "total": "21.60"}, schema, schema)
    with pytest.raises(AssertionError):
        _check({**data, "document_type": "receipt"}, schema, schema)


def test_no_path_is_a_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as raised:
        main([])
    assert raised.value.code == 2
    assert "required: path" in capsys.readouterr().err


def test_quiet_help_mentions_the_summary(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["--help"])
    text = " ".join(capsys.readouterr().out.split())
    assert "do not print warnings or the summary line to stderr" in text
