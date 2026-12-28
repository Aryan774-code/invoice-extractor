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
    invoices = {path.stem for path in accuracy.INVOICES.glob("*.txt")}
    expected = {path.stem for path in accuracy.EXPECTED.glob("*.json")}
    assert invoices == expected and len(invoices) >= 12
    for path in accuracy.EXPECTED.glob("*.json"):
        assert set(json.loads(path.read_text(encoding="utf-8"))) == set(accuracy.FIELDS), path.name


def test_accuracy_over_the_bundled_samples(capsys: pytest.CaptureFixture[str]) -> None:
    report = accuracy.measure()
    with capsys.disabled():
        print("\n" + report.to_text(), end="")

    assert report.total == len(report.samples) * len(accuracy.FIELDS)
    # A regression in any field of any sample shows up here.
    assert report.correct / report.total >= 0.97, report.to_text()
    # The two layouts the samples are known to get wrong; see "Measured accuracy" in the README.
    assert {sample: fields for sample, fields in report.wrong.items() if fields} == {
        "hoshizora-HZ-2026-1207.txt": ["tax", "taxes"],
        "quill-ink-QI-2026-044.txt": ["customer"],
    }


def test_readme_states_the_measured_numbers() -> None:
    report = accuracy.measure()
    readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
    assert f"{report.correct} of {report.total} fields" in readme
    assert f"{len(report.samples)} bundled samples" in readme
    assert not re.search(r"accuracy has not been measured", readme, re.IGNORECASE)


def test_comparison_is_strict_about_values() -> None:
    expected = json.loads((accuracy.EXPECTED / "brightleaf-INV-2041.json").read_text(encoding="utf-8"))
    actual = dict(expected, total=1284.61, vendor="Brightleaf  office supplies ltd.")
    assert not accuracy.field_matches("total", expected, actual)
    assert accuracy.field_matches("vendor", expected, actual)  # case and spacing are not errors
    shorter = dict(expected, line_items=expected["line_items"][:-1])
    assert not accuracy.field_matches("line_items", expected, shorter)
    assert accuracy.main(["--json"]) == 0


# --- schema -------------------------------------------------------------------------


def _check(value: Any, schema: dict[str, Any], root: dict[str, Any], where: str = "$") -> None:
    """A small validator for the part of JSON Schema that the published schema uses."""
    if "$ref" in schema:
        schema = root["$defs"][schema["$ref"].rsplit("/", 1)[1]]
    types = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
    kinds = {"string": str, "number": (int, float), "boolean": bool, "null": type(None), "array": list, "object": dict}
    assert any(isinstance(value, kinds[name]) for name in types), f"{where}: {value!r} is not {types}"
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
    assert skipped == [] and len(invoices) >= 12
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
