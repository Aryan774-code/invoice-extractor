# Reference

Every command, option, setting, exit code and limit of `invoice-extractor`.
A test fails when the command line has an option that is missing from this page.

## Commands

```bash
invoice-extract [options] <file-or-directory>
python -m invoice_extractor [options] <file-or-directory>   # the same
invoice-extract --schema
invoice-extract --json <file-or-directory>                  # for another program
```

The command is also installed under the name `invoice-extractor`. Running it
from another program, the `--json` object and its exit codes are described in
[integration.md](integration.md).

`<file-or-directory>` is one invoice (`.txt`, `.text` or `.pdf`), or a
directory. In a directory every file with one of those suffixes directly
inside it is processed, sorted by name; sub-directories are not entered. A
single file with another suffix is skipped with a message.

Text files are read as UTF-8 (with or without a byte order mark), as UTF-16
when they start with its byte order mark, and otherwise as Windows-1252.
Windows (`\r\n`), Unix and old Mac line endings are all accepted. A form feed
is a page break. PDFs need `pdfplumber` and a text layer.

## Options

| Option | Argument | Default | Meaning |
| --- | --- | --- | --- |
| `--format` | `json` or `csv` | `json` | Output format. JSON is a list with one object per invoice; CSV has one row per line item (one row for an invoice without items) |
| `--json` | | off | Write one JSON object instead: `schema_version`, the invoices, and the files that failed with a reason each. Changes the exit codes (see below). Cannot be combined with `--format csv`. See [integration.md](integration.md) |
| `-o`, `--out` | a file path | stdout | Write the output there, as UTF-8 with `\n` line endings. Missing folders are created; an existing file is replaced. Refused if the file is one of the inputs, or is a new `.txt`/`.text`/`.pdf` file inside the input directory |
| `--dayfirst` | | off | Read numeric dates that could be either order (`03/04/2026`) as day/month. Without it they are read as month/day. Either way the invoice gets a warning. Dates with a day above 12, with a month name, in ISO order or with points are not affected |
| `--strict` | | off | Exit with status 1 if any invoice has a warning or any file was skipped. The output is still written |
| `--max-bytes` | a whole number, 0 or more | `2000000` | Skip a text file larger than this many bytes. A PDF may be 25 times larger on disk, but the text in it may not be longer than this many characters. `0` switches the limit off |
| `--quiet` | | off | Do not print warnings or the summary line to stderr. Messages about skipped files and errors are still printed, and the warnings stay in the output |
| `--schema` | | | Print the JSON Schema of one element of the JSON output and exit. With `--json`, print the schema of the `--json` object. No path is needed |
| `--version` | | | Print `invoice-extract <version>` and exit |
| `-h`, `--help` | | | Print the usage and exit |

## Exit codes

| Code | When |
| --- | --- |
| `0` | At least one invoice was read and the output was written. Warnings alone do not change this |
| `1` | With `--strict` only: some invoice has warnings, or some file was skipped. The output was still written |
| `2` | Nothing was written: wrong usage (unknown option, no path, bad `--max-bytes`), the path does not exist, no file could be read, `--out` is refused or cannot be written. With `--json`: wrong usage only |
| `3` | With `--json` only: a partial result. At least one invoice was read and at least one file failed; the output was written and lists the failures |
| `4` | With `--json` only: an input error. The path does not exist, no file could be read, or `--out` is refused or cannot be written. A JSON object with `status` `error` is written to stdout |

Without `--json` the codes are exactly those of 0.3.0: `0`, `1` and `2`.

## Output streams

- **stdout** (or `--out`): the data, and nothing else.
- **stderr**: `warning: <file>: <text>` for every warning, `invoice-extract:
  <file>: skipped (<reason>)` for every skipped file, `invoice-extract: error:
  <text>` for an error, and last a summary line such as `33 invoice(s)
  processed, 1 with warnings, 1 file(s) skipped, written to out/invoices.csv`.

## Settings

There is no configuration file and the tool reads no environment variables.
Everything is set on the command line. The "date in the future" check uses the
clock of the machine.

Two environment variables matter only to the test suite:

| Variable | Effect |
| --- | --- |
| `INVOICE_EXTRACTOR_NO_SKIPS=1` | A skipped test fails the run. CI sets it on the job that installs the PDF extra |
| `HYPOTHESIS_PROFILE` | `ci` (default: 200 examples per property, fixed seed, no deadline) or `quick` (25 examples) |

## JSON output

One object per invoice, described by
[`schema/invoice.schema.json`](../schema/invoice.schema.json) (JSON Schema,
draft 2020-12). Amounts are numbers, dates are `YYYY-MM-DD` strings, and a
value that was not found is `null`. Line items always have `description`,
`quantity`, `unit_price` and `amount`; `sku`, `discount`,
`discount_rate_percent`, `tax` and `tax_rate_percent` appear only when the
table has such a column and the row has a value.

Six more keys (`withholding`, `withholding_rate_percent`, `withholding_label`,
`withholding_base`, `amount_payable`, `reverse_charge`) appear, all together,
only when the document has a withholding line or a reverse-charge note. See
[features/withholding.md](features/withholding.md). The CSV output does not
have them.

With `--json` the output is one object that holds these invoices under
`invoices`, with a `schema_version`, a `status` and the list of `failures`;
it is described by [`schema/batch.schema.json`](../schema/batch.schema.json)
and in [integration.md](integration.md).

## CSV output

Columns, in order: `source`, `invoice_number`, `invoice_date`, `due_date`,
`vendor`, `customer`, `currency`, `line_no`, `description`, `quantity`,
`unit_price`, `amount`, `subtotal`, `discount`, `shipping`, `tax`,
`tax_rate_percent`, `total`, `warnings`, `taxes`, `sku`, `line_discount`,
`line_discount_percent`, `line_tax`, `line_tax_percent`, `document_type`,
`tax_inclusive`, `rounding`.

New columns are only ever added at the end. Warnings and tax lines are joined
with `; `. Amounts are written as exact decimals, as they stand on the
invoice. Text that a spreadsheet would run as a formula (starting with `=`,
`+`, `-`, `@`, a tab or a carriage return, also after leading whitespace) is
prefixed with a single quote; numbers are not.

## Library

```python
from invoice_extractor import BatchResult, Failure, Invoice, LineItem, TaxLine, extract_invoice, extract_path

extract_invoice(text, source="", *, dayfirst=False, today=None) -> Invoice
extract_path(path, *, dayfirst=False, max_bytes=2000000, today=None) -> BatchResult
```

| Name | Purpose |
| --- | --- |
| `extract_invoice` | Text in, `Invoice` out, already validated. Never limits the size of `text`. `today` replaces the clock for the "date in the future" check |
| `extract_path` | A file or a folder in, a `BatchResult` out: `invoices`, `failures` (each a `Failure` with `source`, `kind`, `reason`), `status`, `error` and `to_dict()`, which is the `--json` object. See [integration.md](integration.md#from-python) |
| `Invoice.to_dict()` | The JSON structure |
| `invoice_extractor.validate.validate_invoice(invoice, today=None)` | The warnings for an `Invoice` you built or changed yourself |
| `invoice_extractor.export.to_json(invoices)`, `to_csv(invoices)` | The two output formats as strings |
| `invoice_extractor.reader.read_document(path, max_bytes=2000000)` | The text of a file. Raises `UnreadableFile`, `FileTooLarge`, `UnsupportedFile` or `PdfSupportMissing` |
| `invoice_extractor.schema.invoice_schema()`, `batch_schema()` | The JSON Schema of one invoice, and of the `--json` object, as dictionaries |
| `invoice_extractor.amounts.parse_amount(text, style=None)` | One amount as a `Decimal`, or `None` |
| `invoice_extractor.dates.parse_date(text, dayfirst=False)` | A date at the start of `text`, or `None` |

## Limits

| Limit | Value | What happens beyond it |
| --- | --- | --- |
| Size of one file | 2,000,000 bytes (`--max-bytes`) | The file is skipped with a message |
| Length of a line | 1000 characters | The rest of the line is not read; a warning says how many characters |
| Run of spaces or tabs | 60 | Narrowed to 60 |
| Digits in an amount | 15 before the decimal point | The value is kept, a warning names it, and no arithmetic is checked for that invoice |
| Digits in a number | 64 | Not read as a number |
| Alternative readings of rows whose digits are separated by single spaces | about 300,000 characters per table | From there on a space is no longer tried as a thousands separator; one warning |
| Lines between the last row of a page and the repeated table header | 12 | The table ends at the first of them |
| Earliest plausible invoice date | 1 January 2000 | A warning |

## Speed

Time grows in step with the size of the input. Measured for version 0.3.0 on
one laptop (Intel Core Ultra 9 185H, Python 3.12, Linux), each for one
megabyte of text in a single file:

| Input | Seconds |
| --- | --- |
| Ordinary item rows (`Widget model 4711  1,234  1,234.56  1,523,447.04`) | about 1.4 |
| A two-line table page repeated 15,000 times, each with its header | about 1.6 (5.6 in 0.2.0, where it grew with the square of the size: 19 seconds for two megabytes, now 3) |
| Rows that are nothing but digits separated by single spaces | about 3.0 (3.8 in 0.2.0) |

A real invoice is a few kilobytes and takes a few milliseconds.

## Checks

The warnings and their rules are listed in
[formats.md](formats.md#validation).
