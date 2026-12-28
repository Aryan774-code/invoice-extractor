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
| `invoice_number` | `Invoice Number:`, `Invoice No.`, `Invoice #`, `Inv No`, or `Invoice <token>`; the token must contain a digit |
| `invoice_date`, `due_date` | Labels such as `Invoice Date`, `Date`, `Issued`, `Due Date`, `Payment due`, `Due` followed by a date |
| `vendor` | A `From:`/`Vendor:`/`Seller:`/`Supplier:` line, otherwise the first line of the document |
| `customer` | `Bill To`, `Sold To`, `Customer`, `Client` (same line or the next one) |
| `currency` | A `Currency: XXX` line, else the most frequent ISO code, else the most frequent symbol |
| `line_items` | Rows after a header line containing e.g. `Description` and `Amount`, up to the totals |
| `subtotal`, `discount`, `shipping`, `tax`, `tax_rate_percent`, `total` | Lines starting with the matching label; the right-most number on the line is the amount |

Number formats `1,234.56` and `1.234,56` are both understood. Dates can be
`2026-12-01`, `1 December 2026`, `Dec 1, 2026`, `01.12.2026`, `01/12/2026` or
`01-12-2026`.

### Validation

Each invoice is checked and the findings are attached as `warnings`:

- a required field (number, date, vendor, currency, total) or the item table is missing;
- a row's quantity x unit price does not equal its amount;
- the rows do not add up to the subtotal;
- subtotal - discount + shipping + tax does not equal the total;
- the tax does not match the stated rate;
- the invoice date is in the future or before 2000, or the due date is before the invoice date;
- a numeric date such as `03/04/2026` is ambiguous (it is still parsed, using `--dayfirst` to decide);
- a row inside the item table could not be parsed.

Amounts are compared with a tolerance of 0.01 (0.02 for the tax-rate check).
Warnings never stop the run; use `--strict` to turn them into a non-zero exit code.

## Architecture

```
file or folder ──> reader.py ──> text ──> extract.py ──> Invoice ──> export.py ──> JSON / CSV
                   (txt, pdf)             │  amounts.py  (money parsing, currency)
                                          │  dates.py    (date parsing)
                                          └─ validate.py (consistency warnings)
```

| Module | Responsibility |
| --- | --- |
| `models.py` | `Invoice` and `LineItem` dataclasses (amounts are `Decimal`) |
| `reader.py` | Reads `.txt` and `.pdf`, lists the files of a folder |
| `amounts.py` | Parses money in US/UK and continental formats, detects the currency |
| `dates.py` | Parses the supported date formats and flags ambiguous ones |
| `extract.py` | Finds the fields, the item table and the totals |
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
| `--strict` | Exit with status 1 if any invoice has warnings |
| `--quiet` | Do not print warnings and the summary to stderr |

Given a directory, every `.txt`, `.text` and `.pdf` file directly inside it is
processed (not recursive). Data goes to stdout or `--out`; warnings and the
summary line go to stderr, so the output can be piped safely.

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
source,invoice_number,invoice_date,due_date,vendor,customer,currency,line_no,description,quantity,unit_price,amount,subtotal,discount,shipping,tax,tax_rate_percent,total,warnings
brightleaf-INV-2041.txt,INV-2041,2026-12-01,2027-01-15,Brightleaf Office Supplies Ltd.,Example Corp,EUR,1,A4 copier paper (box of 5),20,24.50,490.00,1070.50,,,214.10,20,1284.60,
brightleaf-INV-2041.txt,INV-2041,2026-12-01,2027-01-15,Brightleaf Office Supplies Ltd.,Example Corp,EUR,2,Ergonomic desk chair,3,189.00,567.00,1070.50,,,214.10,20,1284.60,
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

The suite (84 tests at the time of writing) runs offline in about a second. It
covers amount and date parsing, the four sample invoices, each validation rule,
both export formats and the CLI. The PDF test builds a small one-page PDF by
hand and reads it back through `pdfplumber`; it is skipped when `pdfplumber`
is not installed. A GitHub Actions workflow runs the suite (without the PDF
extra) on push.

## Limitations

- The sample invoices were written alongside the parser, so parsing them
  cleanly is not evidence of how it performs on invoices from the wild. No
  accuracy has been measured on real documents, and unusual layouts will be
  missed or partly extracted. Check the warnings and the output before relying
  on it.
- English labels only.
- PDF support reads the text layer. Scanned or photographed invoices need OCR,
  which is not included. PDF handling has been tested only on a simple
  generated single-page PDF; multi-column layouts may come out in a different
  line order.
- Item tables are expected to be whitespace-aligned with the columns in the
  order description, quantity, unit price, amount (or quantity first, or
  description and amount only). Rows that wrap onto a second line, tables with
  extra columns (SKU, per-line tax, discount) and pipe-delimited tables are not
  handled.
- Only one invoice per file, and only one tax line per invoice.
- A bare `$` is reported as USD; `1.234` is read as a decimal number, `1,234`
  as one thousand two hundred thirty-four. Spaces as thousands separators
  (`1 234,56`) are not supported.
- In JSON, amounts are emitted as numbers (floats). Internally and in CSV they
  are exact decimals.
- The "date in the future" check uses the clock of the machine running it.

## Roadmap

- Configurable label sets, so other languages can be added without code changes.
- Multiple tax lines and per-line tax.
- Wrapped description rows and tables with extra columns.
- Optional OCR step for scanned PDFs.
- A per-field confidence indicator alongside the warnings.
- XLSX export.

## License

MIT, see [LICENSE](LICENSE).
