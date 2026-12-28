# invoice-extractor

Extracts structured data from invoices that arrive as plain text (and as PDFs
with a text layer, when the optional `pdfplumber` dependency is installed):
invoice number, dates, vendor, customer, currency, line items and
subtotal/tax/total. The result is checked for internal consistency and exported
as JSON or CSV. It works on one file or on a whole folder.

Extraction is done with regular expressions and layout heuristics. There is no
model, no network access and no runtime dependency for text files.

## Why

Typing invoice figures into a spreadsheet is slow and error-prone, and many
invoices follow a handful of predictable layouts. For those, a transparent
parser is enough, and it has one advantage over a black box: when it is unsure
or the numbers do not add up, it can say exactly why. This project is built
around that idea. Every field it cannot find and every arithmetic mismatch is
reported as a warning next to the data instead of being silently guessed.

## What it extracts

| Field | How it is found |
| --- | --- |
| `invoice_number` | `Invoice Number:`, `Invoice No.`, `Invoice #`, `Inv No`, or `Invoice <token>`, or the line below such a label; the token must contain a digit |
| `invoice_date`, `due_date` | Labels such as `Invoice Date`, `Date`, `Issued`, `Due Date`, `Payment due`, `Due` followed by a date |
| `vendor` | A `From:`/`Vendor:`/`Seller:`/`Supplier:` line, otherwise the first line of the document |
| `customer` | `Bill To`, `Sold To`, `Customer`, `Client` (same line or the next one) |
| `currency` | A `Currency: XXX` line, else the most frequent ISO code next to an amount, else the most frequent symbol (`$`, `€`, `£`, `₹`, `Rs.`, `¥`, `C$`, ...) |
| `line_items` | Rows after a header line containing e.g. `Description` and `Amount`, up to the totals |
| `subtotal`, `discount`, `shipping`, `total` | Lines starting with the matching label; the right-most amount on the line counts, dates and percentages do not |
| `taxes` | Every tax line (`VAT`, `GST`, `CGST`, `SGST`, `IGST`, `Sales Tax`, `State tax`, ...) with its label, rate and, if stated, taxable amount |
| `tax`, `tax_rate_percent` | The total tax, and the rate if there is exactly one tax line (otherwise `null`) |

`total` is the invoice total: a `Grand total` or `Total` line wins over
`Total due`, `Amount due` and `Balance due`, in that order.

### Number and date formats

| Written | Read as |
| --- | --- |
| `1,234.56`, `1.234,56`, `1 234,56`, `1'234.56` | 1234.56 (the space may be a normal, non-breaking or narrow one) |
| `1,23,456.00` | 123456.00 (Indian grouping) |
| `1,234` | 1234; with a warning if the document otherwise uses decimal commas |
| `1.234` | 1.234, with a warning unless quantity x unit price confirms it |
| `-75.00`, `75.00-`, `(75.00)` | -75.00 |
| `1,2345.00` | not read; reported as a warning |

Dates can be `2026-12-01`, `2026/12/01`, `1 December 2026`, `01-Dec-2026`,
`Dec 1, 2026`, `01.12.2026`, `01/12/2026` or `01-12-2026`.

### Item tables

Columns may be separated by whitespace or by pipes. Besides description,
quantity, unit price and amount, a table can have a SKU, a discount and a tax
column (amount or rate). They appear as `sku`, `discount`,
`discount_rate_percent`, `tax` and `tax_rate_percent` on the line item, only
when there is a value. Net and gross amount columns next to each other are
told apart; the net one becomes `amount`.

A description that wraps is joined to its row. This is silent when the
indentation, the pipes or a lower-case start make it clear, and a warning
otherwise. A row that does not fit the columns is reported; only its
description and last amount are kept, or nothing in a pipe table. If a single space could either separate
columns or group thousands (`Phase 2 500.00`), quantity x unit price decides;
where that does not help, the row gets a warning.

### Validation

Each invoice is checked and the findings are attached as `warnings`:

- a required field (number, date, vendor, currency, total) or the item table is missing;
- a row's quantity x unit price, less its discount, does not equal its amount;
- the rows do not add up to the subtotal;
- subtotal - discount + shipping + tax does not equal the total;
- a tax line does not match its rate, or the tax lines do not add up to a stated total tax;
- one tax at several rates implies a taxed amount that differs from the subtotal;
- the invoice date is in the future or before 2000, or the due date is before the invoice date;
- a numeric date such as `03/04/2026` is ambiguous (it is still parsed, using `--dayfirst` to decide);
- a row inside the item table could not be parsed, or a column was not recognised;
- a number can be read in two ways, or its separators make no sense;
- the file contains no text.

Amounts are compared with a tolerance of 0.01 (0.02 for the tax-rate check).
Warnings never stop the run; use `--strict` to turn them into a non-zero exit code.
A file that cannot be read (damaged, locked, unsupported) is skipped with a
message and the rest of the batch is still processed.

## Architecture

```
file or folder ──> reader.py ──> text ──> extract.py ──> Invoice ──> export.py ──> JSON / CSV
                   (txt, pdf)             │  amounts.py  (money parsing, currency)
                                          │  dates.py    (date parsing)
                                          │  items.py    (item table)
                                          │  totals.py   (totals block, tax lines)
                                          └─ validate.py (consistency warnings)
```

| Module | Responsibility |
| --- | --- |
| `models.py` | `Invoice`, `LineItem` and `TaxLine` dataclasses (amounts are `Decimal`) |
| `reader.py` | Reads `.txt` and `.pdf`, lists the files of a folder |
| `amounts.py` | Parses money in US/UK, continental, Swiss and Indian formats, detects the currency |
| `dates.py` | Parses the supported date formats and flags ambiguous ones |
| `extract.py` | Finds the header fields and puts the invoice together |
| `items.py` | Recognises the columns of the item table and reads its rows |
| `totals.py` | Reads subtotal, discount, shipping, tax lines and total |
| `validate.py` | Produces the warnings |
| `export.py` | JSON and CSV serialisation |
| `cli.py` | `invoice-extract` command |

## Install

Requires Python 3.11 or newer.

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
```

| Option | Meaning |
| --- | --- |
| `--format json\|csv` | Output format (default `json`) |
| `-o`, `--out FILE` | Write to a file instead of stdout |
| `--dayfirst` | Read ambiguous dates like `03/04/2026` as day/month (default month/day) |
| `--strict` | Exit with status 1 if any invoice has warnings or any file was skipped |
| `--quiet` | Do not print warnings and the summary to stderr |

Given a directory, every `.txt`, `.text` and `.pdf` file directly inside it is
processed (not recursive). Data goes to stdout or `--out`; warnings and the
summary line go to stderr, so the output can be piped safely. An existing
`--out` file is replaced, but never one of the input files.

### Example

[`samples/invoices/`](samples/invoices) contains four synthetic invoices. The
companies are invented and the contact addresses use the reserved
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
    "taxes": [
      {
        "label": "Sales Tax",
        "rate_percent": 8.5,
        "taxable_amount": null,
        "amount": 77.24
      }
    ],
    "total": 1015.99,
    "warnings": [
      "invoice_date is ambiguous; read as 2026-12-05 (month/day order)",
      "due_date is ambiguous; read as 2027-01-04 (month/day order)",
      "totals do not add up: subtotal 908.75 + shipping 25.00 + tax 77.24 = 1010.99, but the total is 1015.99"
    ]
  }
]
```

Batch mode over the folder, as CSV (one row per line item, invoice fields
repeated on each row):

```text
$ invoice-extract samples/invoices --format csv --out out/invoices.csv
warning: tidewater-TL-88213.txt: invoice_date is ambiguous; read as 2026-12-05 (month/day order)
warning: tidewater-TL-88213.txt: due_date is ambiguous; read as 2027-01-04 (month/day order)
warning: tidewater-TL-88213.txt: totals do not add up: subtotal 908.75 + shipping 25.00 + tax 77.24 = 1010.99, but the total is 1015.99
4 invoice(s) processed, 1 with warnings, written to out/invoices.csv
```

First rows of `out/invoices.csv`:

```csv
source,invoice_number,invoice_date,due_date,vendor,customer,currency,line_no,description,quantity,unit_price,amount,subtotal,discount,shipping,tax,tax_rate_percent,total,warnings,taxes,sku,line_discount,line_discount_percent,line_tax,line_tax_percent
brightleaf-INV-2041.txt,INV-2041,2026-12-01,2027-01-15,Brightleaf Office Supplies Ltd.,Example Corp,EUR,1,A4 copier paper (box of 5),20,24.50,490.00,1070.50,,,214.10,20,1284.60,,VAT 20%: 214.10,,,,,
brightleaf-INV-2041.txt,INV-2041,2026-12-01,2027-01-15,Brightleaf Office Supplies Ltd.,Example Corp,EUR,2,Ergonomic desk chair,3,189.00,567.00,1070.50,,,214.10,20,1284.60,,VAT 20%: 214.10,,,,,
```

The optional columns come after `warnings`, so the positions of the older ones
have not changed. Text that a spreadsheet would run as a formula (starting with
`=`, `+`, `-` or `@`) is prefixed with a single quote; numbers are not.

A pipe table with extra columns, a wrapped row and two tax lines, saved as
`chairs.txt`:

```text
Example Traders
Tax Invoice No: GT-7
Invoice Date: 01-Dec-2026

| SKU  | Description  | Qty | Unit Price | Discount | Amount      |
|------|--------------|-----|------------|----------|-------------|
| CH-1 | Office chair | 2   | ₹61,728.00 | 456.00   | 1,23,000.00 |
|      | with armrests |    |            |          |             |

Subtotal    ₹1,23,000.00
CGST @ 9%     ₹11,070.00
SGST @ 9%     ₹11,070.00
Total       ₹1,45,140.00
```

```text
$ invoice-extract chairs.txt
1 invoice(s) processed, 0 with warnings
[
  {
    "source": "chairs.txt",
    "invoice_number": "GT-7",
    "invoice_date": "2026-12-01",
    "due_date": null,
    "vendor": "Example Traders",
    "customer": null,
    "currency": "INR",
    "line_items": [
      {
        "description": "Office chair with armrests",
        "quantity": 2.0,
        "unit_price": 61728.0,
        "amount": 123000.0,
        "sku": "CH-1",
        "discount": 456.0
      }
    ],
    "subtotal": 123000.0,
    "discount": null,
    "shipping": null,
    "tax": 22140.0,
    "tax_rate_percent": null,
    "taxes": [
      {
        "label": "CGST",
        "rate_percent": 9.0,
        "taxable_amount": null,
        "amount": 11070.0
      },
      {
        "label": "SGST",
        "rate_percent": 9.0,
        "taxable_amount": null,
        "amount": 11070.0
      }
    ],
    "total": 145140.0,
    "warnings": []
  }
]
```

### Use as a library

```python
from invoice_extractor import extract_invoice

invoice = extract_invoice(open("invoice.txt", encoding="utf-8").read(), source="invoice.txt")
print(invoice.invoice_number, invoice.total, invoice.warnings)
```

## Tests

```bash
python -m pytest
```

The suite (195 tests at the time of writing) runs offline in about a second. It
covers amount and date parsing, the four sample invoices, item tables, tax
lines, each validation rule, both export formats and the CLI. Three PDF tests
build small one-page PDFs by hand and read them back through `pdfplumber`; they
are skipped when `pdfplumber` is not installed. A GitHub Actions workflow runs the suite (without the PDF
extra) on push.

## Limitations

- The sample invoices were written alongside the parser, so parsing them
  cleanly is not evidence of how it performs on invoices from the wild. No
  accuracy has been measured on real documents, and unusual layouts will be
  missed or partly extracted. Check the warnings and the output before relying
  on it.
- English labels only.
- PDF support reads the text layer. Scanned or photographed invoices need OCR,
  which is not included. PDF handling has been tested only on simple
  generated single-page PDFs; multi-column layouts may come out in a different
  line order.
- Item tables need a header line with names the parser knows. A column it does
  not know is ignored (with a warning) if the columns are clearly separated;
  otherwise rows may be read only partly. HSN/SAC codes are skipped without a
  warning.
- PDF text often loses the alignment of a table. Rows with an empty cell, or
  text columns without clear gaps, are then reported rather than resolved.
- In a table with only a description and an amount, an item that starts with a
  word such as "Delivery" or "Discount" is taken for that totals line.
- Only one invoice per file. Rounding lines ("Round off") and withholding tax
  are not read, so such invoices get a "totals do not add up" warning.
- Per-line taxes are not compared with the tax lines of the totals block.
- A bare `$` is reported as USD, `Rs` as INR and `¥` as JPY.
- In JSON, amounts are emitted as numbers (floats), which are exact up to 15
  significant digits. Internally and in CSV they are exact decimals.
- The "date in the future" check uses the clock of the machine running it.

## Roadmap

- Configurable label sets, so other languages can be added without code changes.
- Optional OCR step for scanned PDFs.
- A per-field confidence indicator alongside the warnings.
- XLSX export.

## License

MIT, see [LICENSE](LICENSE).
