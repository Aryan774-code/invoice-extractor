# Using invoice-extractor from another program

This page is the contract for programs that run `invoice-extract` or import
the package. What it promises stays the same for every 0.4.x release; see
[Stability](#stability). A test runs every example on this page and compares
the output with what is shown, and checks real output against the schema.

## The command

```bash
invoice-extract <file-or-folder> --json
```

The same program is also installed as `invoice-extractor`, and
`python -m invoice_extractor` runs it without a console script. Start it with
an argument list, not through a shell, and give it a timeout: a normal invoice
takes milliseconds, a 2 MB file a few seconds.

`<file-or-folder>` is one `.txt`, `.text` or `.pdf` file, or a folder, of
which the files with those suffixes directly inside it are read (not
sub-folders), sorted by name. PDFs need the optional `pdfplumber` package;
without it a PDF is listed as a failure of kind `pdf_support_missing`. Nothing
is ever sent over a network.

Options that go with `--json`: `--dayfirst`, `--max-bytes N`, `--quiet`,
`--strict` and `--out FILE`, as described in [reference.md](reference.md).
`--json` cannot be combined with `--format csv`.

## Streams

- **Standard output** carries exactly one JSON object and nothing else, as
  UTF-8 (the text itself is ASCII: other characters are `\uXXXX` escapes).
  With `--out FILE` the object goes to the file and standard output stays
  empty, unless the status is `error`: then nothing is written to the file
  and the object goes to standard output.
- **Standard error** carries messages for people: `warning: <file>: <text>`,
  `invoice-extract: <file>: skipped (<reason>)`, `invoice-extract: error:
  <text>` and a summary line. `--quiet` removes the warnings and the summary.
  Do not parse it; everything in it is also in the JSON.
- On a usage error (exit status 2) standard output is empty.

## Exit codes

With `--json`:

| Code | `status` | Meaning |
| --- | --- | --- |
| `0` | `ok` | Success: every file gave an invoice. Invoices may still carry warnings |
| `1` | `ok` | Only with `--strict`: every file gave an invoice, and at least one has warnings |
| `2` | (no JSON) | Bad usage: unknown option, no path, bad `--max-bytes`, `--json` with `--format csv` |
| `3` | `partial` | Partial result: at least one file gave an invoice and at least one failed. The failures are listed. `--strict` does not change this code |
| `4` | `error` | Input error: the path does not exist, no file gave an invoice, or `--out` was refused or could not be written. `error` says which |

Without `--json` the codes are those of 0.3.0 (`0`, `1` with `--strict`, `2`
when nothing was written), listed in [reference.md](reference.md#exit-codes).
There a folder with one unreadable file still exits with `0`, and the
unreadable file is only named on standard error.

## The JSON object

| Key | Type | Meaning |
| --- | --- | --- |
| `schema_version` | integer | `1`. Changes only when a key is removed, renamed or changes its meaning. New keys may be added without a change, so ignore keys you do not know |
| `tool` | string | Always `invoice-extractor` |
| `tool_version` | string | Version of the package |
| `status` | string | `ok`, `partial` or `error`, matching the exit code as in the table above |
| `input` | string | The path that was given, with forward slashes |
| `summary` | object | `files`, `extracted`, `failed`, `with_warnings`: four counts |
| `invoices` | array | One object per file that was read, in file-name order. The shape of each is that of `--format json`: [`schema/invoice.schema.json`](../schema/invoice.schema.json) |
| `failures` | array | One object per file that was not read: `source` (file name), `kind` and `reason` |
| `error` | string or null | Why nothing was extracted, when `status` is `error` |

`kind` is one of `unreadable` (cannot be opened, or damaged), `too_large`
(over `--max-bytes`), `unsupported` (a single file that is not `.txt`, `.text`
or `.pdf`), `pdf_support_missing` and `processing_error` (the extractor failed
on the text; please report it). `reason` and `error` are sentences for people
and their wording may change; branch on `kind`, `status` and the exit code.

An invoice with a withholding line (such as TDS) or a reverse-charge note has
six more keys: `withholding`, `withholding_rate_percent`, `withholding_label`,
`withholding_base`, `amount_payable` and `reverse_charge`. They are present all
together or not at all, so read them with a default. `total` can be before or
after the withholding; to pay an invoice, use `amount_payable` when it is a
number. Their meaning is in
[features/withholding.md](features/withholding.md).

There is no confidence score. What the extractor is unsure about is in each
invoice's `warnings`: a field that was not found is `null` and named there,
and sums that do not add up or numbers that can be read in two ways are
described there. An invoice with an empty `warnings` list passed every check
in [formats.md](formats.md#validation); that is not proof that it is right.
An empty file gives an invoice whose fields are all `null`, with warnings; it
is not a failure.

The whole object is described by
[`schema/batch.schema.json`](../schema/batch.schema.json) (JSON Schema, draft
2020-12), which `invoice-extract --schema --json` prints.

## Examples

These are real runs on bundled files.

One file:

```text
$ invoice-extract samples/batch/saltbush-SB-0098.txt --json
1 invoice(s) processed, 0 with warnings
{
  "schema_version": 1,
  "tool": "invoice-extractor",
  "tool_version": "0.5.2",
  "status": "ok",
  "input": "samples/batch/saltbush-SB-0098.txt",
  "summary": {
    "files": 1,
    "extracted": 1,
    "failed": 0,
    "with_warnings": 0
  },
  "invoices": [
    {
      "source": "saltbush-SB-0098.txt",
      "document_type": "invoice",
      "invoice_number": "SB-0098",
      "invoice_date": "2026-12-09",
      "due_date": null,
      "vendor": "Saltbush Cafe Supplies Pty Ltd",
      "customer": "Brightleaf Office Supplies Ltd.",
      "currency": "AUD",
      "line_items": [
        {
          "description": "Espresso blend 1 kg",
          "quantity": 6.0,
          "unit_price": 38.5,
          "amount": 231.0
        },
        {
          "description": "Paper cups (sleeve of 50)",
          "quantity": 10.0,
          "unit_price": 6.6,
          "amount": 66.0
        },
        {
          "description": "Descaling tablets",
          "quantity": 2.0,
          "unit_price": 16.5,
          "amount": 33.0
        }
      ],
      "subtotal": null,
      "discount": null,
      "shipping": null,
      "tax": 30.0,
      "tax_rate_percent": 10.0,
      "tax_inclusive": true,
      "taxes": [
        {
          "label": "GST",
          "rate_percent": 10.0,
          "taxable_amount": null,
          "amount": 30.0
        }
      ],
      "rounding": null,
      "total": 330.0,
      "warnings": []
    }
  ],
  "failures": [],
  "error": null
}
```

Exit status: `0`.

A folder in which one file fails, here because of a size limit chosen to make
it fail:

```text
$ invoice-extract samples/batch --json --max-bytes 1000
invoice-extract: redwood-RW-88-B.txt: skipped (the file is 1,501 bytes; the limit is 1,000 bytes)
1 invoice(s) processed, 0 with warnings, 1 file(s) skipped
{
  "schema_version": 1,
  "tool": "invoice-extractor",
  "tool_version": "0.5.2",
  "status": "partial",
  "input": "samples/batch",
  "summary": {
    "files": 2,
    "extracted": 1,
    "failed": 1,
    "with_warnings": 0
  },
  "invoices": [
    {
      "source": "saltbush-SB-0098.txt",
      "document_type": "invoice",
      "invoice_number": "SB-0098",
      "invoice_date": "2026-12-09",
      "due_date": null,
      "vendor": "Saltbush Cafe Supplies Pty Ltd",
      "customer": "Brightleaf Office Supplies Ltd.",
      "currency": "AUD",
      "line_items": [
        {
          "description": "Espresso blend 1 kg",
          "quantity": 6.0,
          "unit_price": 38.5,
          "amount": 231.0
        },
        {
          "description": "Paper cups (sleeve of 50)",
          "quantity": 10.0,
          "unit_price": 6.6,
          "amount": 66.0
        },
        {
          "description": "Descaling tablets",
          "quantity": 2.0,
          "unit_price": 16.5,
          "amount": 33.0
        }
      ],
      "subtotal": null,
      "discount": null,
      "shipping": null,
      "tax": 30.0,
      "tax_rate_percent": 10.0,
      "tax_inclusive": true,
      "taxes": [
        {
          "label": "GST",
          "rate_percent": 10.0,
          "taxable_amount": null,
          "amount": 30.0
        }
      ],
      "rounding": null,
      "total": 330.0,
      "warnings": []
    }
  ],
  "failures": [
    {
      "source": "redwood-RW-88-B.txt",
      "kind": "too_large",
      "reason": "the file is 1,501 bytes; the limit is 1,000 bytes"
    }
  ],
  "error": null
}
```

Exit status: `3`.

A path that does not exist:

```text
$ invoice-extract samples/missing --json
invoice-extract: error: No such file or directory: samples/missing
{
  "schema_version": 1,
  "tool": "invoice-extractor",
  "tool_version": "0.5.2",
  "status": "error",
  "input": "samples/missing",
  "summary": {
    "files": 0,
    "extracted": 0,
    "failed": 0,
    "with_warnings": 0
  },
  "invoices": [],
  "failures": [],
  "error": "No such file or directory: samples/missing"
}
```

Exit status: `4`.

## From Python

```python
from invoice_extractor import extract_path

result = extract_path("samples/batch", max_bytes=1000)
print(result.status, len(result.invoices), len(result.failures))
for invoice in result.invoices:
    print(invoice.source, invoice.invoice_number, invoice.total, invoice.currency, invoice.warnings)
for failure in result.failures:
    print(failure.source, failure.kind, failure.reason)
print(sorted(result.to_dict()))
```

```text
partial 1 1
saltbush-SB-0098.txt SB-0098 330.00 AUD []
redwood-RW-88-B.txt too_large the file is 1,501 bytes; the limit is 1,000 bytes
['error', 'failures', 'input', 'invoices', 'schema_version', 'status', 'summary', 'tool', 'tool_version']
```

| Name | Purpose |
| --- | --- |
| `extract_path(path, *, dayfirst=False, max_bytes=2000000, today=None)` | One file or one folder in, a `BatchResult` out. Raises `FileNotFoundError` if the path does not exist and `OSError` if a folder cannot be listed; a file that cannot be read is a failure in the result, not an exception |
| `BatchResult.invoices` | List of `Invoice` (amounts are `Decimal`, dates are `date`) |
| `BatchResult.failures` | List of `Failure` with `source`, `kind`, `reason` |
| `BatchResult.status`, `BatchResult.error` | As in the JSON |
| `BatchResult.to_dict()` | The JSON object above |
| `SCHEMA_VERSION` | `1` |
| `extract_invoice(text, source="", *, dayfirst=False, today=None)` | Text of one invoice in, `Invoice` out; see [reference.md](reference.md#library) |

## Other machine-readable output

- `invoice-extract <path> --format json` (the default format) prints a bare
  JSON array of invoices, as in 0.3.0. It has no `schema_version` and no list
  of failures; use `--json` in new code.
- `invoice-extract <path> --format csv` prints one row per line item; the
  columns are in [reference.md](reference.md#csv-output).
- `invoice-extract --schema` prints the schema of one invoice, and
  `invoice-extract --schema --json` that of the whole object.

## Stability

The tool stays at 0.x. Within 0.5.x these will not change:

- the command line above: the `--json` flag and the two command names;
- the exit codes `0` to `4` and their meaning with `--json`, and `0` to `2`
  without it;
- the keys of the JSON object, their types, the values of `status` and `kind`,
  and the keys and types of an invoice as published in the two schema files
  (keys may be added);
- `extract_path`, `BatchResult`, `Failure`, `extract_invoice` and
  `Invoice.to_dict()` as described here.

Everything else may change in any release: the values that are extracted from
a given file (fixes change them, and the changelog says how), the wording of
warnings, reasons and messages on standard error, and every function not
named above.
