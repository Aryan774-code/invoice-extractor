"""Measure field accuracy over the bundled sample invoices.

Every file in ``samples/invoices`` has a hand-written answer in
``samples/expected`` with the same name. This script extracts each sample,
compares it field by field, and prints how many fields were right.

    python scripts/measure_accuracy.py            # table for the main set
    python scripts/measure_accuracy.py --holdout  # the held-out set in samples/holdout
    python scripts/measure_accuracy.py --holdout2 # the second held-out set in samples/holdout2
    python scripts/measure_accuracy.py --json     # the same numbers as JSON

The main set was used to find and fix bugs, so its score says that the
documented layouts still work. The held-out set was written after those fixes
and nothing was changed because of it. The second held-out set was scored once
before anything was changed (samples/holdout2/first-score-0.3.0.json) and then
led to fixes, so it is a regression set now. All are synthetic and were written
alongside the tool; none is an estimate of accuracy on real-world invoices.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from invoice_extractor import extract_invoice
from invoice_extractor.reader import read_text_file

ROOT = Path(__file__).resolve().parent.parent
INVOICES = ROOT / "samples" / "invoices"
EXPECTED = ROOT / "samples" / "expected"
HOLDOUT_INVOICES = ROOT / "samples" / "holdout" / "invoices"
HOLDOUT_EXPECTED = ROOT / "samples" / "holdout" / "expected"
HOLDOUT2_INVOICES = ROOT / "samples" / "holdout2" / "invoices"
HOLDOUT2_EXPECTED = ROOT / "samples" / "holdout2" / "expected"

#: Fields compared as they are. ``line_items`` and ``taxes`` are compared as whole lists.
SCALAR_FIELDS = (
    "document_type", "invoice_number", "invoice_date", "due_date", "vendor", "customer", "currency",
    "subtotal", "discount", "shipping", "tax", "rounding", "total",
)  # fmt: skip
ITEM_KEYS = ("description", "quantity", "unit_price", "amount")
TAX_KEYS = ("label", "rate_percent", "amount")
FIELDS = (*SCALAR_FIELDS, "line_items", "taxes")


def _comparable(value: Any) -> Any:
    """Numbers compare by value (3 == 3.0), text ignores case and repeated spaces."""
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, int | float):
        return Decimal(str(value)).normalize()
    return " ".join(str(value).split()).casefold()


def _rows(entries: list[dict[str, Any]], keys: tuple[str, ...]) -> list[tuple[Any, ...]]:
    return [tuple(_comparable(entry.get(key)) for key in keys) for entry in entries]


def field_matches(name: str, expected: dict[str, Any], actual: dict[str, Any]) -> bool:
    """Whether ``actual[name]`` equals ``expected[name]``; lists must match row for row."""
    if name == "line_items":
        return _rows(expected[name], ITEM_KEYS) == _rows(actual[name], ITEM_KEYS)
    if name == "taxes":
        return _rows(expected[name], TAX_KEYS) == _rows(actual[name], TAX_KEYS)
    return bool(_comparable(expected[name]) == _comparable(actual[name]))


@dataclass
class Report:
    """Which fields were right, per sample."""

    samples: list[str] = field(default_factory=list)
    name: str = "bundled"  #: which set was measured
    wrong: dict[str, list[str]] = field(default_factory=dict)  #: sample -> fields that differ

    @property
    def per_field(self) -> dict[str, int]:
        """Field -> number of samples where it was right."""
        return {name: sum(name not in self.wrong[sample] for sample in self.samples) for name in FIELDS}

    @property
    def correct(self) -> int:
        return sum(self.per_field.values())

    @property
    def total(self) -> int:
        return len(self.samples) * len(FIELDS)

    @property
    def fully_correct(self) -> int:
        return sum(not self.wrong[sample] for sample in self.samples)

    def to_dict(self) -> dict[str, Any]:
        return {
            "set": self.name,
            "samples": len(self.samples),
            "fields_per_sample": len(FIELDS),
            "fields_correct": self.correct,
            "fields_total": self.total,
            "samples_fully_correct": self.fully_correct,
            "per_field": self.per_field,
            "wrong": {sample: fields for sample, fields in self.wrong.items() if fields},
        }

    def to_text(self) -> str:
        count = len(self.samples)
        lines = [f"{'field':<16} correct"]
        lines += [f"{name:<16} {right}/{count}" for name, right in self.per_field.items()]
        lines.append("")
        lines.append(
            f"{self.correct} of {self.total} fields correct "
            f"({100 * self.correct / self.total:.1f}%) over {count} {self.name} samples; "
            f"{self.fully_correct} of {count} samples fully correct"
        )
        for sample, fields in self.wrong.items():
            if fields:
                lines.append(f"  {sample}: wrong {', '.join(fields)}")
        return "\n".join(lines) + "\n"


def measure(invoices: Path = INVOICES, expected_dir: Path = EXPECTED, name: str = "bundled") -> Report:
    """Extract every sample and compare it with its expected answer."""
    report = Report(name=name)
    for path in sorted(invoices.glob("*.txt")):
        expected = json.loads((expected_dir / f"{path.stem}.json").read_text(encoding="utf-8"))
        actual = extract_invoice(read_text_file(path), source=path.name, today=date(2027, 1, 1)).to_dict()
        report.samples.append(path.name)
        report.wrong[path.name] = [name for name in FIELDS if not field_matches(name, expected, actual)]
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--json", action="store_true", help="print the numbers as JSON")
    parser.add_argument("--holdout", action="store_true", help="measure the held-out set in samples/holdout")
    parser.add_argument("--holdout2", action="store_true", help="measure the second held-out set in samples/holdout2")
    args = parser.parse_args(argv)
    if args.holdout2:
        report = measure(HOLDOUT2_INVOICES, HOLDOUT2_EXPECTED, "second held-out")
    elif args.holdout:
        report = measure(HOLDOUT_INVOICES, HOLDOUT_EXPECTED, "held-out")
    else:
        report = measure()
    sys.stdout.write(json.dumps(report.to_dict(), indent=2) + "\n" if args.json else report.to_text())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
