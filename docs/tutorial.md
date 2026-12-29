# Tutorial: five minutes with the bundled invoices

Everything here uses files that come with the repository, so you can follow
along without an invoice of your own. The output shown is real: a test runs
each command on this page and compares the result with the text below it.

Install first (see the [README](../README.md#install)), then run the commands
from the root of the repository.

## 1. One invoice to JSON

`samples/invoices/brightleaf-INV-2041.txt` is a plain invoice with three rows
and 20% VAT. Have a look at it, then extract it:

```text
$ invoice-extract samples/invoices/brightleaf-INV-2041.txt
1 invoice(s) processed, 0 with warnings
[
  {
    "source": "brightleaf-INV-2041.txt",
    "document_type": "invoice",
    "invoice_number": "INV-2041",
    "invoice_date": "2026-12-01",
    "due_date": "2027-01-15",
    "vendor": "Brightleaf Office Supplies Ltd.",
    "customer": "Example Corp",
    "currency": "EUR",
    "line_items": [
      {
        "description": "A4 copier paper (box of 5)",
        "quantity": 20.0,
        "unit_price": 24.5,
        "amount": 490.0
      },
      {
        "description": "Ergonomic desk chair",
        "quantity": 3.0,
        "unit_price": 189.0,
        "amount": 567.0
      },
      {
        "description": "Whiteboard markers, assorted",
        "quantity": 10.0,
        "unit_price": 1.35,
        "amount": 13.5
      }
    ],
    "subtotal": 1070.5,
    "discount": null,
    "shipping": null,
    "tax": 214.1,
    "tax_rate_percent": 20.0,
    "tax_inclusive": false,
    "taxes": [
      {
        "label": "VAT",
        "rate_percent": 20.0,
        "taxable_amount": null,
        "amount": 214.1
      }
    ],
    "rounding": null,
    "total": 1284.6,
    "warnings": []
  }
]
```

The first line (the summary) goes to stderr and the JSON to stdout, so
`invoice-extract file.txt > result.json` saves only the data. The output is
always a list, also for one file.

## 2. An invoice with problems

`tidewater-TL-88213.txt` has a total that is five dollars too high and dates
written `12/05/2026`, which could be 5 December or 12 May. Ask for CSV this
time, one row per line item:

```text
$ invoice-extract samples/invoices/tidewater-TL-88213.txt --format csv
warning: tidewater-TL-88213.txt: invoice_date is ambiguous; read as 2026-12-05 (month/day order)
warning: tidewater-TL-88213.txt: due_date is ambiguous; read as 2027-01-04 (month/day order)
warning: tidewater-TL-88213.txt: totals do not add up: subtotal 908.75 + shipping 25.00 + tax 77.24 = 1010.99, but the total is 1015.99
1 invoice(s) processed, 1 with warnings
source,invoice_number,invoice_date,due_date,vendor,customer,currency,line_no,description,quantity,unit_price,amount,subtotal,discount,shipping,tax,tax_rate_percent,total,warnings,taxes,sku,line_discount,line_discount_percent,line_tax,line_tax_percent,document_type,tax_inclusive,rounding
tidewater-TL-88213.txt,TL-88213,2026-12-05,2027-01-04,Tidewater Logistics Inc.,Brightleaf Office Supplies Ltd.,USD,1,"Pallet freight, zone B",4,185.00,740.00,908.75,,25.00,77.24,8.5,1015.99,"invoice_date is ambiguous; read as 2026-12-05 (month/day order); due_date is ambiguous; read as 2027-01-04 (month/day order); totals do not add up: subtotal 908.75 + shipping 25.00 + tax 77.24 = 1010.99, but the total is 1015.99",Sales Tax 8.5%: 77.24,,,,,,invoice,false,
tidewater-TL-88213.txt,TL-88213,2026-12-05,2027-01-04,Tidewater Logistics Inc.,Brightleaf Office Supplies Ltd.,USD,2,Customs paperwork handling,2,60.00,120.00,908.75,,25.00,77.24,8.5,1015.99,"invoice_date is ambiguous; read as 2026-12-05 (month/day order); due_date is ambiguous; read as 2027-01-04 (month/day order); totals do not add up: subtotal 908.75 + shipping 25.00 + tax 77.24 = 1010.99, but the total is 1015.99",Sales Tax 8.5%: 77.24,,,,,,invoice,false,
tidewater-TL-88213.txt,TL-88213,2026-12-05,2027-01-04,Tidewater Logistics Inc.,Brightleaf Office Supplies Ltd.,USD,3,Fuel surcharge,1,48.75,48.75,908.75,,25.00,77.24,8.5,1015.99,"invoice_date is ambiguous; read as 2026-12-05 (month/day order); due_date is ambiguous; read as 2027-01-04 (month/day order); totals do not add up: subtotal 908.75 + shipping 25.00 + tax 77.24 = 1010.99, but the total is 1015.99",Sales Tax 8.5%: 77.24,,,,,,invoice,false,
```

Three things to notice:

- The warnings are printed, and they are also in the data (the `warnings`
  column, or the `warnings` list in JSON), so they travel with the file.
- The data is still there. A warning never stops the run.
- Invoice-level fields repeat on every row, so the file can be filtered or
  pivoted as it is.

If your invoices write the day first, say so. `--quiet` hides the warnings
and the summary line:

```text
$ invoice-extract samples/invoices/tidewater-TL-88213.txt --format csv --dayfirst --quiet
source,invoice_number,invoice_date,due_date,vendor,customer,currency,line_no,description,quantity,unit_price,amount,subtotal,discount,shipping,tax,tax_rate_percent,total,warnings,taxes,sku,line_discount,line_discount_percent,line_tax,line_tax_percent,document_type,tax_inclusive,rounding
tidewater-TL-88213.txt,TL-88213,2026-05-12,2027-04-01,Tidewater Logistics Inc.,Brightleaf Office Supplies Ltd.,USD,1,"Pallet freight, zone B",4,185.00,740.00,908.75,,25.00,77.24,8.5,1015.99,"invoice_date is ambiguous; read as 2026-05-12 (day/month order); due_date is ambiguous; read as 2027-04-01 (day/month order); totals do not add up: subtotal 908.75 + shipping 25.00 + tax 77.24 = 1010.99, but the total is 1015.99",Sales Tax 8.5%: 77.24,,,,,,invoice,false,
tidewater-TL-88213.txt,TL-88213,2026-05-12,2027-04-01,Tidewater Logistics Inc.,Brightleaf Office Supplies Ltd.,USD,2,Customs paperwork handling,2,60.00,120.00,908.75,,25.00,77.24,8.5,1015.99,"invoice_date is ambiguous; read as 2026-05-12 (day/month order); due_date is ambiguous; read as 2027-04-01 (day/month order); totals do not add up: subtotal 908.75 + shipping 25.00 + tax 77.24 = 1010.99, but the total is 1015.99",Sales Tax 8.5%: 77.24,,,,,,invoice,false,
tidewater-TL-88213.txt,TL-88213,2026-05-12,2027-04-01,Tidewater Logistics Inc.,Brightleaf Office Supplies Ltd.,USD,3,Fuel surcharge,1,48.75,48.75,908.75,,25.00,77.24,8.5,1015.99,"invoice_date is ambiguous; read as 2026-05-12 (day/month order); due_date is ambiguous; read as 2027-04-01 (day/month order); totals do not add up: subtotal 908.75 + shipping 25.00 + tax 77.24 = 1010.99, but the total is 1015.99",Sales Tax 8.5%: 77.24,,,,,,invoice,false,
```

In a script, `--strict` turns warnings into exit status 1, so a batch with a
doubtful invoice can be stopped before it reaches the books.

## 3. A whole folder

Give a folder and every `.txt`, `.text` and `.pdf` file directly inside it is
processed. `--out` writes to a file and creates the folder if needed:

```text
$ invoice-extract samples/invoices --format csv --out out/invoices.csv
warning: tidewater-TL-88213.txt: invoice_date is ambiguous; read as 2026-12-05 (month/day order)
warning: tidewater-TL-88213.txt: due_date is ambiguous; read as 2027-01-04 (month/day order)
warning: tidewater-TL-88213.txt: totals do not add up: subtotal 908.75 + shipping 25.00 + tax 77.24 = 1010.99, but the total is 1015.99
33 invoice(s) processed, 1 with warnings, written to out/invoices.csv
```

The folder holds US, European and Indian layouts, credit notes, tables that
run over two and three pages, and yen, won and dong amounts. Open a few next
to their rows in `out/invoices.csv`. A file that cannot be read is skipped
with a message and the rest is still processed. Keep the output out of the
input folder, or give it a suffix other than `.txt`, `.text` or `.pdf`;
otherwise the next run would try to read it as an invoice, and the tool
refuses to write it.

## 4. Other number formats

Nothing has to be configured for other number formats. This yen invoice has
no decimals and a tax line called "Consumption tax":

```text
$ invoice-extract samples/invoices/hoshizora-HZ-2026-1207.txt --format csv
1 invoice(s) processed, 0 with warnings
source,invoice_number,invoice_date,due_date,vendor,customer,currency,line_no,description,quantity,unit_price,amount,subtotal,discount,shipping,tax,tax_rate_percent,total,warnings,taxes,sku,line_discount,line_discount_percent,line_tax,line_tax_percent,document_type,tax_inclusive,rounding
hoshizora-HZ-2026-1207.txt,HZ-2026-1207,2026-12-07,2027-01-31,"Hoshizora Trading Co., Ltd.",Kestrel Cloud Hosting GmbH,JPY,1,Ceramic tea set (6 pieces),3,4115,12345,15557,,,1555,10,17112,,Consumption tax 10%: 1555,,,,,,invoice,false,
hoshizora-HZ-2026-1207.txt,HZ-2026-1207,2026-12-07,2027-01-31,"Hoshizora Trading Co., Ltd.",Kestrel Cloud Hosting GmbH,JPY,2,Gift wrapping,3,330,990,15557,,,1555,10,17112,,Consumption tax 10%: 1555,,,,,,invoice,false,
hoshizora-HZ-2026-1207.txt,HZ-2026-1207,2026-12-07,2027-01-31,"Hoshizora Trading Co., Ltd.",Kestrel Cloud Hosting GmbH,JPY,3,Express courier,1,2222,2222,15557,,,1555,10,17112,,Consumption tax 10%: 1555,,,,,,invoice,false,
```

10% of 15,557 is 1,555.7, and the invoice says 1,555. For a currency without
decimals the checks allow a difference of one or two whole units, so this is
not reported. [formats.md](formats.md) lists every number and date format.

## 5. From Python

```python
from pathlib import Path

from invoice_extractor import extract_invoice

text = Path("samples/invoices/deccan-DE-2026-0456.txt").read_text(encoding="utf-8")
invoice = extract_invoice(text, source="deccan-DE-2026-0456.txt")
print(invoice.invoice_number, invoice.currency, invoice.total)
for line in invoice.taxes:
    print(line.label, line.rate, line.amount)
print(invoice.warnings)
```

```text
DE/2026/0456 INR 148683.00
CGST 9 11340.27
SGST 9 11340.27
[]
```

Amounts are `decimal.Decimal` and dates are `datetime.date`. `invoice.to_dict()`
gives the same structure as the JSON output.

## Where next

- [reference.md](reference.md): every option, exit code and limit.
- [troubleshooting.md](troubleshooting.md): what the common messages mean.
- [accuracy.md](accuracy.md): what has been measured, and what has not.
