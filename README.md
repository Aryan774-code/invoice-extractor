# invoice-extractor

Extracts structured data from invoices that arrive as plain text (and as PDFs
with a text layer, when the optional `pdfplumber` dependency is installed):
invoice number, dates, vendor, customer, currency, line items and
subtotal/tax/total. The result is checked for internal consistency and exported
as JSON or CSV. It works on one file or on a whole folder.

Extraction is done with regular expressions and layout heuristics. There is no
model, no network access and no runtime dependency for text files.

**Documentation:** [tutorial](docs/tutorial.md) (five minutes, bundled files only) ·
[reference](docs/reference.md) (every option, exit code and limit) ·
[integration](docs/integration.md) (running it from another program) ·
[formats](docs/formats.md) (what is recognised) ·
[accuracy](docs/accuracy.md) ·
[troubleshooting](docs/troubleshooting.md) ·
[security](SECURITY.md) · [contributing](CONTRIBUTING.md) · [changelog](CHANGELOG.md)

## Why

Typing invoice figures into a spreadsheet is slow and error-prone, and many
invoices follow a handful of predictable layouts. For those, a transparent
parser is enough, and it has one advantage over a black box: when it is unsure
or the numbers do not add up, it can say exactly why. A missing number,
date, vendor, currency or total and every arithmetic mismatch is reported as a warning
next to the data instead of being silently guessed. A missing customer or due date is
just `null`, as many invoices have none.

## What it extracts

| Field | How it is found |
| --- | --- |
| `document_type` | `credit_note` when the document is titled `Credit Note` or `Credit Memo`, otherwise `invoice` |
| `invoice_number` | `Invoice Number:`, `Invoice No.`, `Invoice #`, `Inv No`, or `Invoice <token>`, or the line below such a label. On a credit note its own number is tried first |
| `invoice_date`, `due_date` | Labels such as `Invoice Date`, `Date`, `Issued`, `Due Date`, `Payment due`, `Due` followed by a date |
| `vendor` | `From:`, `Vendor:`, `Seller:`, `Supplier:` (same line or below it), otherwise the first name in the header that is not a title, a date or a label |
| `customer` | `Bill To`, `Sold To`, `Invoice To`, `Customer`, `Client`, `Buyer`, `Billing Address` (same line or below it); a bare `To:` when there is nothing else |
| `currency` | What stands at the total, else a `Currency: XXX` line, else the header of the item table, else the amounts in the rows; remarks come last ([the order](docs/formats.md#currency)) |
| `line_items` | Rows after a header line containing e.g. `Description` and `Amount`, up to the totals, across pages |
| `subtotal`, `discount`, `shipping`, `total` | Lines starting with the matching label; the right-most amount on the line counts |
| `taxes`, `tax`, `tax_rate_percent` | Every tax line (`VAT`, `GST`, `CGST`, `SGST`, `IGST`, `Sales Tax`, `Consumption tax`, ...) with label, rate and amount; their sum; the rate if there is one line |
| `tax_inclusive` | `true` when a tax line says the tax is already in the total (`VAT included`, `of which VAT`) |
| `rounding` | A `Round off` or `Rounding` line, with its sign |
| `withholding`, `amount_payable`, `reverse_charge` and three more | Tax the customer keeps back (`TDS`, `Withholding tax`, `WHT`) and reverse-charge notes; only present when the document has one. See [withholding](docs/features/withholding.md) |
| `warnings` | Everything that is missing, ambiguous or does not add up |

Numbers may be written `1,234.56`, `1.234,56`, `1 234,56`, `1'234.56` or
`1,23,456.00`; negative ones as `-75.00`, `75.00-` or `(75.00)`. The details,
the date formats, the item-table rules and the full list of checks are in
[docs/formats.md](docs/formats.md).

## Install

Requires Python 3.11 or newer.

### Install a release

Download the wheel (`invoice_extractor-<version>-py3-none-any.whl`) from the
[Releases page](https://github.com/Aryan774-code/invoice-extractor/releases)
and install the file:

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows; on Linux/macOS: source .venv/bin/activate
pip install invoice_extractor-0.5.9-py3-none-any.whl
pip install pdfplumber           # only if you want to read PDFs
```

Do **not** run `pip install invoice-extractor`. This project is not published
on PyPI, so that name there is not this tool. Install from a release file or
from a clone.

### Install from a clone

```bash
git clone https://github.com/Aryan774-code/invoice-extractor.git
cd invoice-extractor
python -m venv .venv
.venv\Scripts\activate          # Windows; on Linux/macOS: source .venv/bin/activate
pip install -e ".[dev]"         # text invoices only
pip install -e ".[dev,pdf]"     # also read PDFs (installs pdfplumber)
```

## Usage

```bash
invoice-extract <file-or-dir> --format json|csv
python -m invoice_extractor <file-or-dir>      # the same, without the console script
```

| Option | Meaning |
| --- | --- |
| `--format json\|csv` | Output format (default `json`) |
| `--json` | One JSON object for another program: `schema_version`, the invoices and the files that failed. Exit status 3 when only some files could be read, 4 when none could |
| `-o`, `--out FILE` | Write to a file instead of stdout |
| `--dayfirst` | Read ambiguous dates like `03/04/2026` as day/month (default month/day) |
| `--strict` | Exit with status 1 if any invoice has warnings or any file was skipped |
| `--max-bytes N` | Skip files whose text is larger than N bytes (default 2000000; 0 for no limit) |
| `--quiet` | Do not print warnings or the summary line to stderr |
| `--schema` | Print the JSON Schema of the JSON output and exit (with `--json`: of the `--json` object) |
| `--version`, `-h`, `--help` | Print the version or the help and exit |

Given a directory, every `.txt`, `.text` and `.pdf` file directly inside it is
processed (not recursive). Data goes to stdout or `--out`; warnings and the
summary line go to stderr, so the output can be piped safely. Exit codes and
every limit are in [docs/reference.md](docs/reference.md).

### Example

[`samples/invoices/`](samples/invoices) contains synthetic invoices, and
[`samples/expected/`](samples/expected) the hand-written correct answer for
each. The companies are invented and the contact addresses use the reserved
`example.com` domain. One of them, `tidewater-TL-88213.txt`, contains a
deliberately wrong total and US-style slash dates to show the warnings. This
is the actual output:

```text
$ invoice-extract samples/invoices/tidewater-TL-88213.txt --format json
warning: tidewater-TL-88213.txt: invoice_date is ambiguous; read as 2026-12-05 (month/day order)
warning: tidewater-TL-88213.txt: due_date is ambiguous; read as 2027-01-04 (month/day order)
warning: tidewater-TL-88213.txt: totals do not add up: subtotal 908.75 + shipping 25.00 + tax 77.24 = 1010.99, but the total is 1015.99
1 invoice(s) processed, 1 with warnings
[
  {
    "source": "tidewater-TL-88213.txt",
    "document_type": "invoice",
    "invoice_number": "TL-88213",
    "invoice_date": "2026-12-05",
    "due_date": "2027-01-04",
    "vendor": "Tidewater Logistics Inc.",
    "customer": "Brightleaf Office Supplies Ltd.",
    "currency": "USD",
    "line_items": [
      {
        "description": "Pallet freight, zone B",
        "quantity": 4.0,
        "unit_price": 185.0,
        "amount": 740.0
      },
      {
        "description": "Customs paperwork handling",
        "quantity": 2.0,
        "unit_price": 60.0,
        "amount": 120.0
      },
      {
        "description": "Fuel surcharge",
        "quantity": 1.0,
        "unit_price": 48.75,
        "amount": 48.75
      }
    ],
    "subtotal": 908.75,
    "discount": null,
    "shipping": 25.0,
    "tax": 77.24,
    "tax_rate_percent": 8.5,
    "tax_inclusive": false,
    "taxes": [
      {
        "label": "Sales Tax",
        "rate_percent": 8.5,
        "taxable_amount": null,
        "amount": 77.24
      }
    ],
    "rounding": null,
    "total": 1015.99,
    "warnings": [
      "invoice_date is ambiguous; read as 2026-12-05 (month/day order)",
      "due_date is ambiguous; read as 2027-01-04 (month/day order)",
      "totals do not add up: subtotal 908.75 + shipping 25.00 + tax 77.24 = 1010.99, but the total is 1015.99"
    ]
  }
]
```

The [tutorial](docs/tutorial.md) goes on from here: a whole folder as CSV,
`--dayfirst`, `--strict`, PDFs and the library.

### Use as a library

```python
from pathlib import Path

from invoice_extractor import extract_invoice

text = Path("samples/invoices/brightleaf-INV-2041.txt").read_text(encoding="utf-8")
invoice = extract_invoice(text, source="brightleaf-INV-2041.txt")
print(invoice.invoice_number, invoice.total, invoice.warnings)
```

The package is typed (it ships a `py.typed` marker). `extract_invoice` itself
has no size limit; the 2 MB limit belongs to the file reader
(`reader.read_document`) that the command line uses. The shape of the JSON
output is published as a JSON Schema in
[`schema/invoice.schema.json`](schema/invoice.schema.json)
(`invoice-extract --schema` prints it).

### Use from another program

`invoice-extract <file-or-folder> --json` writes one JSON object to standard
output and nothing else: a `schema_version`, the invoices with their
warnings, and a list of the files that could not be read, each with a reason.
One unreadable file does not stop the rest; the exit status is then 3. From
Python, `from invoice_extractor import extract_path` returns the same. The
shape, the exit codes and real examples are in
[docs/integration.md](docs/integration.md).

## Measured accuracy

Three labelled sets are bundled, all synthetic and all written alongside the
tool by the same author. None is an estimate of accuracy on real invoices,
which has not been measured and will be lower.

| Set | Samples | Fields correct | Samples fully correct |
| --- | --- | --- | --- |
| Main set, version 0.2.0 (before this round's fixes) | 33 | 485 of 495 (98.0%) | 25 of 33 |
| Main set, version 0.3.0 (after them) | 33 | 495 of 495 (100.0%) | 33 of 33 |
| First held-out set, versions 0.3.0 to 0.5.9 | 8 | 116 of 120 (96.7%) | 5 of 8 |
| Second held-out set, first score with the 0.3.0 code | 20 | 297 of 300 (99.0%) | 18 of 20 |
| Second held-out set after the fixes it led to (not independent) | 20 | 300 of 300 (100.0%) | 20 of 20 |

The main set covers US, European and Indian formats, credit notes, tables over
two and three pages, several tax lines, discounts, round-off lines and
currencies without decimals. Its 100% is a tuned number: ten wrong fields led
to nine fixes in 0.3.0, so it only shows that those layouts work now and will
catch a regression. The two held-out sets are the honest figures: each was
written and labelled before the extractor was run on it and scored once. The
first (96.7%) has never been fixed towards. The second (99.0% on the first
score) then led to two fixes, so its 100% is tuned as well. Both are small,
and both were written by the tool's author within what the documentation says
is supported, so they are easier than invoices from a stranger. Per-field
numbers, what each set contains and what is still wrong are in
[docs/accuracy.md](docs/accuracy.md).

```bash
python scripts/measure_accuracy.py             # main set
python scripts/measure_accuracy.py --holdout   # first held-out set
python scripts/measure_accuracy.py --holdout2  # second held-out set
```

## Tests

```bash
python -m pytest                              # the suite
python -m pytest --cov=invoice_extractor      # with coverage, as CI runs it
ruff check . && mypy src                      # lint and types
```

The suite runs offline. Besides example-based tests it has property-based
tests ([hypothesis](https://hypothesis.readthedocs.io/)) for amount and date
parsing, the totals check and the CSV export, run with a fixed seed so every
run tries the same examples. The PDF tests build small PDFs by hand and are
skipped when `pdfplumber` is not installed. The examples in this README and in
the tutorial are run by the tests and compared with the text shown.

GitHub Actions runs the suite on Python 3.11 to 3.14 on Linux and once on
Windows, plus one job with the PDF extra in which a skipped test counts as a
failure, a lint job, a type job and a build job. Pushing a version tag builds
the wheel and sdist and attaches them to a GitHub Release.

## Limitations

The full list is in [docs/formats.md](docs/formats.md#limitations). The ones
that matter most:

- Nothing has been measured on real documents. Unusual layouts will be missed
  or partly extracted. Check the warnings and the output before relying on it.
- English labels only. One invoice per file. No OCR: scanned PDFs yield no text.
- Withholding tax and reverse-charge notes are read in English only, and have not
  been measured on independent samples.
- Item tables need a header line with names the parser knows.
- Time grows in step with the size of the file, about 1.5 to 3 seconds per
  megabyte of dense table rows on a laptop; the command line skips files over
  2 MB unless told otherwise.
- In JSON, amounts are floats, exact up to 15 significant digits. In CSV and
  in the library they are exact decimals.

## Stability

This tool stays at 0.x; no 1.0 is planned. Within 0.5.x the JSON written by
`--json`, the exit codes and the library entry points described in
[docs/integration.md](docs/integration.md#stability) will not change (keys
may be added). Everything else may: above all the values extracted from a
given file, which every fix changes, and the wording of warnings.

## Roadmap

- Configurable label sets, so other languages can be added without code changes.
- Optional OCR step for scanned PDFs.
- A per-field confidence indicator alongside the warnings.
- XLSX export.

## License

MIT, see [LICENSE](LICENSE).
