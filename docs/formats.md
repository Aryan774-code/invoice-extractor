# Formats and rules

What `invoice-extractor` recognises, how it decides, and where it stops.
The short version is in the [README](../README.md#what-it-extracts).

## Fields

| Field | How it is found |
| --- | --- |
| `document_type` | `credit_note` when the first column of a line is the title `Credit Note` or `Credit Memo`, alone or followed by a number, a date or a word such as `(Original)`. The title with a number counts only above the item table, and neither counts below the title `INVOICE`. So an item `Credit note CN-9`, or a remark such as "Credit note: issued on request", does not turn an invoice into one. In a column further right the title counts as well (`Acme Ltd          CREDIT NOTE`), but `Credit Note No: CN-9` there only without the title `INVOICE` and without the number of an invoice before it. A header without a title that names an invoice and then a credit note is read as an invoice, with a warning |
| `invoice_number` | `Invoice Number:`, `Invoice No.`, `Invoice #`, `Inv No`, or `Invoice <token>`, or the line below such a label; the token must contain a digit. A number printed in groups (`Invoice No: 2026 0042`, `RE-2026 0042`, `2026 / 42`) is kept with its spaces when nothing else stands in the column. An address in the next column (`Invoice Number      45 Market Road`) is not the number. The number of a pro-forma or original invoice is used only when there is no other. On a credit note, `Credit Note No`, `Credit Note Ref`, `Credit No`, `Memo No` and the like are tried first, then a plain `Number` or `Document No`. A number after `Original`, `Against` or `Reference to` is that of the invoice it corrects and is never used |
| `invoice_date`, `due_date` | Labels such as `Invoice Date`, `Date`, `Dated`, `Issued`, `Date of issue`, `Due Date`, `Payment due`, `Due` followed by a date. Dates of something else (`Order Date`, `Delivery date`, `Job Date`, ...) do not count: a plain `Date` with another word right before it is left out, except for words such as `Tax`, `Bill` or `Document` and the end of a name (`Harbour Ltd Date: ...`). Nor does a `Date` or `dated` after the number of an order, quotation, delivery note, contract or original invoice, in the same column or the one to the left (`PO No: 88      Date: ...`), unless the line begins with the invoice's own number. On a credit note, `Credit Note Date` and `Date` come before `Invoice Date`, and a date after `Original`, `Against`, `Ref` or the number of an invoice is left out. A label without other words before it (`Date`, `Invoice Date`, `Due Date`) comes before a longer one such as `Statement Date` or `Receipt Date`. The dates of other papers and payments (`PO Issue Date`, `Permit issued`, `Last Invoice Date`, `Previous balance due`, `Deposit due`) are never used |
| `vendor` | The name at a `From:`, `Vendor:`, `Seller:`, `Supplier:`, `Issued by:`, `Billed by:`, `Bill From:`, `Invoice from:` or `Service provider:` label (see [Parties](#parties)), otherwise the first line of the document that is not a title such as `INVOICE INV-7`, `TAX INVOICE (ORIGINAL)`, `FINAL INVOICE` or `INVOICE / BILL OF SUPPLY`, a copy mark or stamp (`ORIGINAL FOR RECIPIENT`, `DUPLICATE`, `PAID`), or a date of the document (`Date of issue: ...`, `Due 15 January 2027`). A greeting, a legal note or a religious heading is skipped too (`Thank you for your order!`, `Subject to Pune Jurisdiction`, `\|\| Shree Ganesh \|\|`), unless an address, the customer or the rest of the sentence follows. A slogan (`Quality you can trust`), or an invocation that could be the name of a shop (`Jai Shree Ram`), gives no vendor. `Thank You Gifts` and `Shree Ganesh Traders` are names. A name beside the title counts too. If that line is another field or a label (`Bill To`, `Contract Ref: C-12`, `Payment terms 30 days`), the name below a `From`, `Vendor`, `Seller` or `Supplier` without a colon is used, and without one there is no vendor. `Sold by` counts only then, and only for a name with a legal form (`Ltd`, `Inc`), as it is often a salesperson. The name below `Remit To` or `Pay To` is not used: it can be a bank |
| `customer` | `Bill To`, `Billed To`, `Invoice To`, `Sold To`, `Customer`, `Client`, `Buyer` (see [Parties](#parties)). A bare `To: Example Corp` is used only when none of those is present, and only if what follows starts with a capital letter and is not a date; then a `To` alone in its column |
| `currency` | A `Currency: XXX` line, else the most frequent ISO code next to an amount, after a money word (`Amount (CAD)`, `all amounts in CAD`) or between a money word and its amount (`Total NOK 51 000,63`; the label may have up to three words when it begins the line, as in `Amount to pay NOK 51 000,63`), else the most frequent symbol. A code may stand before a symbol (`CAD $50.00`, `Total CAD: $50.00`), and `CDN` beside a `$` is CAD. `Total AU$50.00` also tells what a bare `$` in the rows means, unless another total has a bare `$`. When the amounts have a symbol that the code cannot stand for, the one in the totals counts, then the more frequent one, so "a fee of USD 15" on an invoice in pounds changes nothing. The totals decide before the rest of the invoice, and that before remarks: what follows the last total, and sentences above the items. `All amounts in CAD` also comes before a code in a remark, and an amount marked as a conversion (`approx. USD 735.00`) does not count. There is no currency when two totals with different codes weigh the same, or when the totals have a bare `$` and only a remark about another amount names a currency (`Late fee CAD 20`). Symbols are `$`, `€`, `£`, `₹`, `Rs.`, `¥`, `₩`, `₫`, `C$` and others. A code inside ordinary text (`CAD drafting`, `Contact: RON SMITH`) is ignored |
| `line_items` | Rows after a header line containing e.g. `Description` and `Amount`, up to the totals |
| `subtotal`, `discount`, `shipping`, `total` | Lines starting with the matching label; the right-most amount on the line counts; dates, percentages and times (`within 14 days`) do not, nor does a bare number inside a sentence |
| `taxes` | Every tax line (`VAT`, `GST`, `CGST`, `SGST`, `IGST`, `HST`, `PST`, `Sales Tax`, `State tax`, `Consumption tax`, ...) with its label, rate and, if stated, taxable amount. `GST/HST` is one label. A registration number (`VAT No: ...`, `GST # ...`, `Tax Identification Number: ...`) is not a tax line |
| `tax`, `tax_rate_percent` | The total tax, and the rate if there is exactly one tax line (otherwise `null`) |
| `tax_inclusive` | `true` when a tax line says the tax is already in the total: `VAT included (20%)`, `Includes GST`, `of which VAT` |
| `rounding` | A `Round off`, `Rounding` or `Rounded off` line, with its sign. The sign may be on the number (`-0.40`), in brackets (`Round off (-) 0.40`) or a word (`Less: Round off 0.40`) |

`total` is the invoice total: a `Grand total` or `Total` line wins over
`Total due`, `Amount due` (also `Amount payable`, `Amount to pay`, `Amount to
be paid`) and `Balance due`, in that order.

### Parties

The name stands right after the label, in the next column, or below the label in
the same column. For `Bill To` and the like, a name right below the label comes
before one in the next column, which is often the vendor's address. So `From:` and `Bill To:` may stand side by side, and the right
column may hold the invoice number and dates. Another label, a line such as
`Invoice Date: ...`, a heading such as `Remit To`, `Salesperson` or `Ship Via`, a title or a date is never taken for a name: `From: 1 November
2026   To: 30 November 2026` is a billing period. An `Attn:` line is skipped, unless
only an address follows; then the person is the customer.

The label may say more: `Customer Name`, `Client Details`, `Bill To Address`,
`Buyer (Bill to)`, `Bill To / Ship To`, with or without a colon. A name ends where
another field begins, if that has a colon: `Harbour Ltd Invoice Date: ...`. What
stands before the field must look like a name; `Bank account: ...` and `Contract
Ref: ...` are labels as a whole. `Customer Mobile: ...` or `Client Manager: ...` do
not name the customer.

## Number and date formats

| Written | Read as |
| --- | --- |
| `1,234.56`, `1.234,56`, `1 234,56`, `1'234.56` | 1234.56 (the space may be a normal, non-breaking or narrow one) |
| `1,23,456.00` | 123456.00 (Indian grouping) |
| `1,234` | 1234; with a warning if the document otherwise uses decimal commas |
| `1.234` | 1.234, with a warning unless quantity x unit price confirms it. It is 1234, without a warning, in a document that writes decimal commas (`2.500,00`), in an item row that only adds up that way (`2.000  12.500  25.000.000`), and in a yen, won or dong invoice that does not group its thousands with commas |
| `-75.00`, `75.00-`, `(75.00)` | -75.00 |
| `1,2345.00` | not read; reported as a warning |

Dates can be `2026-12-01`, `2026/12/01`, `1 December 2026`, `01-Dec-2026`,
`Dec 1, 2026`, `01.12.2026`, `01/12/2026` or `01-12-2026`. Day numbers may
carry `st`, `nd`, `rd` or `th`, with or without `of` before the month, a weekday
may stand in front (`Friday, 15 January 2027`), and a two-digit year is read as 20xx. `01.12.2026`
is always day first; for `01/12/2026` and `01-12-2026` the order is taken from
the numbers when one is above 12, and otherwise from `--dayfirst`, with a warning.

## Item tables

Columns may be separated by whitespace or by pipes. Besides description,
quantity, unit price and amount, a table can have a SKU, a discount and a tax
column (amount or rate). They appear as `sku`, `discount`,
`discount_rate_percent`, `tax` and `tax_rate_percent` on the line item, only
when there is a value. Net and gross amount columns next to each other are
told apart; the net one becomes `amount`.

A tax column may hold a code or a word in place of a rate (`T1`, `S`, `GST`, `Exempt`,
`No VAT`). It is not reported, and the rest of the row is read as usual. A quantity or a
price may have a unit (`10 kg`, `2.00/kg`, `50.00 per week`) if quantity x unit price
gives the amount.

A description that wraps is joined to its row. This is silent when the
indentation, the pipes or a lower-case start make it clear, and a warning
otherwise. A row that does not fit the columns is reported, also when
its quantity and price are left in the description; only its description and last amount are kept, or nothing in a pipe table. If a single space could either separate
columns or group thousands (`Phase 2 500.00`), quantity x unit price decides;
where that does not help, the row gets a warning.

A table may run over several pages. When the header line comes again on the
next page, the rows below it are added to the same table, and whatever stands
between the last row of a page and the repeated header (page footer, page
number, a carried-forward subtotal, the next page's heading) is left out. A
form feed in a text file is a page break; PDF pages are separated the same way.

## Validation

Each invoice is checked and the findings are attached as `warnings`:

- a required field (number, date, vendor, currency, total) or the item table is missing;
- a row's quantity x unit price, less its discount, does not equal its amount (on a credit
  note a row may also have the opposite sign: quantity 50, amount -240.00);
- the rows do not add up to the subtotal;
- subtotal - discount + shipping + tax + rounding does not equal the total (tax marked as
  included is not added again; on a credit note the discount reduces the credit);
- a tax line does not match its rate, or the tax lines do not add up to a stated total tax;
- one tax at several rates implies a taxed amount that differs from the subtotal;
- the invoice date is in the future or before 2000, or the due date is before the invoice date;
- something with a digit stands after `Due Date`, `Invoice Date` or a similar label but is
  not a date the tool can read, or it is payment terms such as `Net 30`;
- a numeric date such as `03/04/2026` is ambiguous (it is still parsed, using `--dayfirst` to decide);
- a row inside the item table could not be parsed, or a column was not recognised;
- a number can be read in two ways, or its separators make no sense;
- an amount has more than 15 digits (it is kept, but no arithmetic is checked with it);
- a line was longer than 1000 characters and was cut;
- the file contains no text.

Amounts are compared with a tolerance of one minor unit of the invoice's
currency, and two for anything computed from a rate: 0.01 and 0.02 for most
currencies, 1 and 2 for yen, won and dong, which have no cents. A negative
total is a warning on an invoice but not on a credit note.
Warnings never stop the run; use `--strict` to turn them into a non-zero exit code.
A file that cannot be read (damaged, locked, unsupported, larger than
`--max-bytes`) or cannot be processed is skipped with a message and the rest
of the batch is still processed.


## Modules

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
| `batch.py` | A file or folder in, invoices and failures out (`extract_path`) |
| `export.py` | JSON and CSV serialisation |
| `schema.py` | JSON Schema of the JSON output |
| `cli.py` | `invoice-extract` command |


## Limitations

- Accuracy is measured on bundled synthetic samples only (see
  [accuracy.md](accuracy.md)). Nothing has been measured on real
  documents, and unusual layouts will be missed or partly extracted. Check the
  warnings and the output before relying on it.
- English labels only.
- PDF support reads the text layer. Scanned or photographed invoices need OCR,
  which is not included. Above the item table, a wide gap between two words of
  a PDF page separates columns. Columns that stand closer together than about
  one and a half times the height of the text are read as one. PDF handling has
  been tested only on generated PDFs of one and two pages, with up to four columns.
- Item tables need a header line with names the parser knows. A column it does
  not know is ignored (with a warning) if the columns are clearly separated;
  otherwise rows may be read only partly. HSN/SAC codes are skipped without a
  warning.
- PDF text often loses the alignment of a table. Rows with an empty cell, or
  text columns without clear gaps, are then reported rather than resolved.
- In a table with only a description and an amount, an item that starts with a
  word such as "Delivery" or "Discount" is taken for that totals line.
- A name that is made of words for labels only, or a single word before a field
  such as `Date:` or `Tel:` ("Crane Tel: ..."), is not told from a longer label and
  is then missed. A company's name that begins with "Customer", "Client" or "Buyer"
  and has no legal form after it can be read as the customer.
- A name of one word below `Bill To`, or one that begins with a number, is missed
  when the next column has the name of a company and no street follows it. Beside
  the title, what begins with a number and a space is taken for an address.
- Only one invoice per file.
- Withholding tax and reverse-charge notes are read in English only; what is
  and is not recognised is in [features/withholding.md](features/withholding.md).
- A table that continues on another page is only joined when its header line is
  repeated there. Without a repeated header, page footers and headings inside
  the table are reported as rows that could not be parsed.
- A tax line marked as included is accepted both when the subtotal contains
  the tax and when it does not, so one kind of wrong total goes unnoticed.
- Currencies without cents are JPY, KRW and VND. Currencies with three
  decimals (KWD, BHD) are not known.
- Limits that keep odd input fast: runs of more than 60 spaces are narrowed,
  characters beyond column 1000 of a line are not read (with a warning),
  numbers with more than 64 digits are not read, and after about 300,000
  characters of alternative readings of rows with space-separated digits a
  space is no longer tried as a thousands separator (with a warning). Time
  grows in step with the size of the input; see
  [reference.md](reference.md#speed) for measured figures.
- An unknown column name ("Weeks", "Rate/week") is ignored with a warning, and
  the quantity and unit price of those rows are then not read.
- A discount line must start with "Discount" or "Total discount"; "Less:
  courtesy discount" is not read. A tax line in brackets is not read either.
- Per-line taxes are not compared with the tax lines of the totals block.
- A bare `$` is reported as USD, `Rs` as INR and `¥` as JPY, also on a Canadian invoice
  that never says `CAD`.
- Greetings, notes, religious headings and slogans above the vendor are known by their
  usual English and Indian wording. Another one can still be taken for the vendor.
- In JSON, amounts are emitted as numbers (floats), which are exact up to 15
  significant digits. Internally and in CSV they are exact decimals.
- The "date in the future" check uses the clock of the machine running it.

