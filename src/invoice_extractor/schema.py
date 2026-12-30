"""JSON Schema for the JSON output, built from the dataclasses in :mod:`.models`.

``invoice_schema`` describes one element of the array that ``invoice-extract
--format json`` prints, which is what :meth:`Invoice.to_dict` returns.
``batch_schema`` describes the object that ``invoice-extract --json`` prints,
which holds such invoices and the files that failed. Both are derived
from the dataclass fields, so a field added to the models cannot be forgotten
here: ``invoice_schema`` raises if ``to_dict`` returns a key it cannot describe.
"""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

from invoice_extractor.batch import FAILURE_KINDS, SCHEMA_VERSION, STATUSES, TOOL_NAME, BatchResult, Failure
from invoice_extractor.models import DOCUMENT_TYPES, Invoice, LineItem, TaxLine

SCHEMA_DIALECT = "https://json-schema.org/draft/2020-12/schema"
SCHEMA_ID = "https://github.com/Aryan774-code/invoice-extractor/blob/main/schema/invoice.schema.json"
BATCH_SCHEMA_ID = "https://github.com/Aryan774-code/invoice-extractor/blob/main/schema/batch.schema.json"

_TEXT = {"type": "string"}
_OPTIONAL_TEXT = {"type": ["string", "null"]}
_NUMBER = {"type": "number"}
_OPTIONAL_NUMBER = {"type": ["number", "null"]}
_OPTIONAL_DATE = {"type": ["string", "null"], "format": "date"}

#: Output key -> (schema, description). Keys are checked against ``to_dict``.
_LINE_ITEM: dict[str, tuple[dict[str, Any], str]] = {
    "description": (_TEXT, "Text of the row, wrapped lines joined."),
    "quantity": (_OPTIONAL_NUMBER, "Quantity, if the table has such a column."),
    "unit_price": (_OPTIONAL_NUMBER, "Price per unit, if the table has such a column."),
    "amount": (_NUMBER, "Amount of the row (net, when both net and gross are shown)."),
    "sku": (_TEXT, "Item code. Only present when the row has one."),
    "discount": (_NUMBER, "Discount on the row as an amount. Only present when stated."),
    "discount_rate_percent": (_NUMBER, "Discount on the row in percent. Only present when stated."),
    "tax": (_NUMBER, "Tax on the row as an amount. Only present when stated."),
    "tax_rate_percent": (_NUMBER, "Tax rate of the row in percent. Only present when stated."),
}
_LINE_ITEM_REQUIRED = ("description", "quantity", "unit_price", "amount")

_TAX_LINE: dict[str, tuple[dict[str, Any], str]] = {
    "label": (_TEXT, "Name of the tax as written, such as VAT or CGST."),
    "rate_percent": (_OPTIONAL_NUMBER, "Rate in percent, if the line states one."),
    "taxable_amount": (_OPTIONAL_NUMBER, "Amount the tax was charged on, if the line states it."),
    "amount": (_NUMBER, "Amount of this tax."),
}

_WHEN_NOTED = "Only present, with the other five, when the document has a withholding line or a reverse-charge note."
_INVOICE: dict[str, tuple[dict[str, Any], str]] = {
    "source": (_TEXT, "File name the invoice was read from; empty when extracted from a string."),
    "document_type": (
        {"type": "string", "enum": list(DOCUMENT_TYPES)},
        "credit_note when a line starts with \"Credit Note\" or \"Credit Memo\", otherwise invoice.",
    ),
    "invoice_number": (_OPTIONAL_TEXT, "Number of the document; on a credit note, the credit note's own number."),
    "invoice_date": (_OPTIONAL_DATE, "Date of issue, ISO 8601."),
    "due_date": (_OPTIONAL_DATE, "Payment due date, ISO 8601."),
    "vendor": (_OPTIONAL_TEXT, "Who issued the document."),
    "customer": (_OPTIONAL_TEXT, "Who it is addressed to."),
    "currency": (
        {"type": ["string", "null"], "pattern": "^[A-Z]{3}$"},
        "ISO 4217 code. A bare $ is reported as USD and Rs as INR.",
    ),
    "line_items": ({"type": "array", "items": {"$ref": "#/$defs/line_item"}}, "Rows of the item table, in order."),
    "subtotal": (_OPTIONAL_NUMBER, "Sum of the rows before invoice-level discount, shipping and tax."),
    "discount": (_OPTIONAL_NUMBER, "Invoice-level discount, always without a sign."),
    "shipping": (_OPTIONAL_NUMBER, "Shipping, delivery, freight or postage."),
    "tax": (_OPTIONAL_NUMBER, "Total tax: the stated total tax, otherwise the sum of taxes."),
    "tax_rate_percent": (_OPTIONAL_NUMBER, "Rate of the tax when there is exactly one tax line, else null."),
    "tax_inclusive": (
        {"type": "boolean"},
        "True when a tax line says the tax is already part of the total (\"VAT included\").",
    ),
    "taxes": ({"type": "array", "items": {"$ref": "#/$defs/tax_line"}}, "Every tax line of the totals block."),
    "rounding": (_OPTIONAL_NUMBER, "A signed \"Round off\" line; part of the total."),
    "total": (_OPTIONAL_NUMBER, "The invoice total. Negative on most credit notes."),
    "warnings": (
        {"type": "array", "items": _TEXT},
        "Everything that was not found, was doubtful, or does not add up.",
    ),
    **{
        key: (schema, f"{text} {_WHEN_NOTED}")
        for key, (schema, text) in {
            "withholding": (_OPTIONAL_NUMBER, "Tax the customer keeps back (TDS, withholding tax), without a sign."),
            "withholding_rate_percent": (_OPTIONAL_NUMBER, "Its rate, when there is exactly one withholding line."),
            "withholding_label": (_OPTIONAL_TEXT, "Its name as written; several names are joined with \" + \"."),
            "withholding_base": (_OPTIONAL_NUMBER, "The amount it was computed on, when the line states it."),
            "amount_payable": (
                _OPTIONAL_NUMBER,
                "What the document says is left to pay after the withholding: a line such as \"Net payable\", "
                "or the total itself when the withholding is taken off above it.",
            ),
            "reverse_charge": (
                {"type": ["boolean", "null"]},
                "True when a note says the customer accounts for the tax, false when the document says that "
                "does not apply, null when it says neither.",
            ),
        }.items()
    },
}
#: Keys of an invoice that may be missing; the others are always there.
_INVOICE_OPTIONAL = (
    "withholding", "withholding_rate_percent", "withholding_label", "withholding_base", "amount_payable",
    "reverse_charge",
)  # fmt: skip
_INVOICE_REQUIRED = tuple(key for key in _INVOICE if key not in _INVOICE_OPTIONAL)


_COUNT = {"type": "integer", "minimum": 0}
_FAILURE: dict[str, tuple[dict[str, Any], str]] = {
    "source": (_TEXT, "File name."),
    "kind": (
        {"type": "string", "enum": list(FAILURE_KINDS)},
        "unreadable: cannot be opened or is damaged. too_large: over --max-bytes. unsupported: not .txt, .text "
        "or .pdf. pdf_support_missing: a PDF, and pdfplumber is not installed. processing_error: the extractor "
        "failed on its text.",
    ),
    "reason": (_TEXT, "The same as a sentence for a person. The wording may change."),
}
_SUMMARY: dict[str, tuple[dict[str, Any], str]] = {
    "files": (_COUNT, "Files looked at: extracted plus failed."),
    "extracted": (_COUNT, "Length of invoices."),
    "failed": (_COUNT, "Length of failures."),
    "with_warnings": (_COUNT, "Invoices whose warnings list is not empty."),
}
_BATCH: dict[str, tuple[dict[str, Any], str]] = {
    "schema_version": (
        {"type": "integer", "enum": [SCHEMA_VERSION]},
        "Changes only when a key is removed, renamed or changes its meaning.",
    ),
    "tool": ({"type": "string", "enum": [TOOL_NAME]}, "Always invoice-extractor."),
    "tool_version": (_TEXT, "Version of the package that wrote this."),
    "status": (
        {"type": "string", "enum": list(STATUSES)},
        "ok: every file gave an invoice (exit status 0, or 1 with --strict and warnings). partial: some files "
        "failed (3). error: no file gave an invoice, or the output could not be written (4).",
    ),
    "input": (_TEXT, "The path that was given, with forward slashes."),
    "summary": ({"$ref": "#/$defs/summary"}, "Counts."),
    "invoices": ({"type": "array", "items": {"$ref": "#/$defs/invoice"}}, "One entry per file that was read."),
    "failures": ({"type": "array", "items": {"$ref": "#/$defs/failure"}}, "One entry per file that was not."),
    "error": (_OPTIONAL_TEXT, "Why nothing was extracted, when status is error; otherwise null."),
}


def _object(
    title: str, fields: dict[str, tuple[dict[str, Any], str]], required: tuple[str, ...] | None = None
) -> dict[str, Any]:
    return {
        "title": title,
        "type": "object",
        "properties": {name: {**schema, "description": text} for name, (schema, text) in fields.items()},
        "required": list(required if required is not None else fields),
        "additionalProperties": False,
    }


def _check_keys() -> None:
    """Fail loudly if ``to_dict`` and this module have drifted apart."""
    one = Decimal(1)
    full_item = LineItem("x", one, one, one, sku="x", discount=one, discount_rate=one, tax=one, tax_rate=one)
    produced = (
        (Invoice(withholding=one).to_dict(), _INVOICE),
        (full_item.to_dict(), _LINE_ITEM),
        (TaxLine("x", one).to_dict(), _TAX_LINE),
        (BatchResult().to_dict(), _BATCH),
        (BatchResult().to_dict()["summary"], _SUMMARY),
        (Failure("x", "unreadable", "x").to_dict(), _FAILURE),
    )
    for output, described in produced:
        if set(output) != set(described):
            raise RuntimeError(f"schema is out of date for the keys {sorted(set(output) ^ set(described))}")


def invoice_schema() -> dict[str, Any]:
    """Return the JSON Schema (draft 2020-12) of one extracted invoice."""
    _check_keys()
    schema: dict[str, Any] = {
        "$schema": SCHEMA_DIALECT,
        "$id": SCHEMA_ID,
        "$comment": "Generated by invoice-extract --schema; do not edit by hand.",
    }
    schema.update(_object("Invoice", _INVOICE, _INVOICE_REQUIRED))
    schema["description"] = (
        "One invoice extracted by invoice-extractor. Amounts are JSON numbers; "
        "a value that was not found is null and named in warnings."
    )
    schema["$defs"] = {
        "line_item": _object("LineItem", _LINE_ITEM, _LINE_ITEM_REQUIRED),
        "tax_line": _object("TaxLine", _TAX_LINE),
    }
    return schema


def schema_json() -> str:
    """Return :func:`invoice_schema` as pretty-printed JSON, as shipped in ``schema/invoice.schema.json``."""
    return json.dumps(invoice_schema(), indent=2) + "\n"


def batch_schema() -> dict[str, Any]:
    """Return the JSON Schema (draft 2020-12) of the object that ``invoice-extract --json`` prints."""
    one = invoice_schema()
    schema: dict[str, Any] = {
        "$schema": SCHEMA_DIALECT,
        "$id": BATCH_SCHEMA_ID,
        "$comment": "Generated by invoice-extract --schema --json; do not edit by hand.",
    }
    schema.update(_object("Batch", _BATCH))
    schema["description"] = (
        "What invoice-extract --json writes for one file or folder: the invoices that were "
        "extracted and the files that failed."
    )
    invoice = {key: value for key, value in one.items() if key not in ("$schema", "$id", "$comment", "$defs")}
    schema["$defs"] = {
        "invoice": invoice,
        "summary": _object("Summary", _SUMMARY),
        "failure": _object("Failure", _FAILURE),
        **one["$defs"],
    }
    return schema


def batch_schema_json() -> str:
    """Return :func:`batch_schema` as pretty-printed JSON, as shipped in ``schema/batch.schema.json``."""
    return json.dumps(batch_schema(), indent=2) + "\n"
