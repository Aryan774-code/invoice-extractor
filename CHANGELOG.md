# Changelog

## 0.2.0 - 2026-12-29

### Changes to existing output

Read these before upgrading; results for the same file can differ from 0.1.0.

- JSON: three new keys on every invoice, `document_type`, `tax_inclusive` and
  `rounding`. CSV: the same three as new columns at the end.
- Credit notes: `invoice_number` is now the credit note's own number
  (`Credit Note No: CN-5`), where it used to be empty or the number of the
  invoice referred to. A discount now reduces the credit, and a negative total
  is no longer a warning on a credit note.
- Currency: an ISO code inside ordinary text no longer counts. "CAD drafting
  services $500.00" is now USD (was CAD) and "Contact: RON SMITH" gives no
  currency (was RON). A code still counts next to an amount, after a money word
  (`Amount (CAD)`, `all amounts in CAD`), alone in a column, or on a
  `Currency:` line.
- Numbers: in a document that writes decimal commas (`2.500,00`), `3.000` is
  now 3000 without a warning (was 3.0 with a warning).
- Tax: "VAT included (20%) 20.00" is recorded with `tax_inclusive: true` and no
  longer added to the total, so such invoices lose their "totals do not add up"
  warning. "VAT: CHE-000.000.000" is no longer read as a tax of 0.
- Yen, won and dong: checks allow a difference of 1 (2 for rates) instead of
  0.01, and warnings show whole numbers ("tax 130 does not match 10% of 1234").
- "Round off" lines are read, so invoices with one lose their "totals do not
  add up" warning.
- Multi-page tables: page footers between the last row of a page and a repeated
  table header are dropped, where they used to end the table or be reported as
  rows that could not be parsed. PDF pages are joined with a form feed.
- Files larger than 2 MB are skipped by the command line (`--max-bytes`), lines
  longer than 1000 characters are cut with a warning, and runs of more than 60
  spaces are narrowed.
- `invoice-extract` with no path is still an error, but `path` is now optional
  in the usage line because `--schema` needs none.

### Added

- `rounding`: "Round off -0.40", "Rounding", "Rounded off" lines, part of the
  total check.
- `document_type` (`invoice` or `credit_note`) and `tax_inclusive`.
- Measured accuracy: twelve bundled samples with hand-written expected results
  in `samples/expected`, and `scripts/measure_accuracy.py`. 177 of 180 fields
  are correct on those samples. This is not a figure for real-world invoices.
- A JSON Schema of the output: `schema/invoice.schema.json`,
  `invoice-extract --schema`, `invoice_extractor.schema.invoice_schema()`.
- `--max-bytes N`, and `reader.FileTooLarge`.
- `py.typed`, project URLs and Python 3.11 to 3.14 classifiers. The version is
  now defined once, in `invoice_extractor/__init__.py`.
- CI: Windows, a job with the PDF extra where a skipped test fails, ruff, mypy,
  coverage with a floor, and a build check.

### Fixed

- A number with more than 28 digits crashed the whole batch. Amounts with more
  than 15 digits are now reported as a warning, numbers with more than 64
  digits are not read, and a file that cannot be processed is skipped.
- Tables that continue on a second page lost rows when the page footer started
  with a word such as "Thank" or "Payment".
- A 60 KB file of space-padded lines took seconds; a megabyte now takes well
  under one. The bookkeeping of long tables was quadratic.
- The CSV formula guard could be bypassed by leading whitespace (` =1+1`).
- `--quiet` help now says that it also hides the summary line.
- Stray `/digest.md` and `/digest.json` lines removed from `.gitignore`.

## 0.1.0

First version: text and PDF input, header fields, item table, totals,
validation warnings, JSON and CSV export. Later work on 0.1.0, before 0.2.0:

### Added

- Several tax lines per invoice (`taxes` in JSON and CSV, `TaxLine` in the API),
  checked against their rates, a stated total tax, the subtotal and the total.
  `tax` is now their sum; `tax_rate_percent` is empty when there is more than one.
- Pipe-delimited item tables, wrapped descriptions, and SKU, discount and tax
  columns on line items. Doubtful rows are reported as warnings.
- Spaces (also non-breaking and narrow) and apostrophes as thousands separators,
  Indian grouping, `Rs.`, dollar signs with a country (`C$`), currency symbols
  after the amount, and more currencies.
- Warnings for numbers that can be read in two ways (`1.234`).
- Dates written `01-Dec-2026` and `2026/12/01`; numbers and dates below their label.
- CSV columns after `warnings`: `taxes`, `sku`, `line_discount`,
  `line_discount_percent`, `line_tax`, `line_tax_percent`.

### Fixed

- Numbers with a space or apostrophe as separator were cut (`1 234,56` became
  234.56), `0,125` was read as 125, and lakh amounts without decimals were rejected.
  Numbers with impossible separators are now reported instead of repaired.
- Totals lost their sign on credit notes (`-84.00`, `(84.00)`, `84.00-`).
- `Total items: 3`, `Total paid`, `Total excl. VAT`, `Total tax` and dates or counts
  after the amount were taken for the total.
- `Tax Invoice No: 55`, VAT registration numbers, `Net 30 days` and delivery dates or
  addresses were taken for amounts.
- Items such as "Delivery van hire" or "Note pads" ended the item table.
- An order or delivery date was used as the invoice date; an address below "INVOICE"
  as the invoice number; "INVOICE #55" as the vendor; "Customer No" as the customer.
- One damaged or locked file stopped the whole batch.
- `--out` could overwrite an input invoice; an unwritable `--out` gave a traceback.
- CSV cells could be run as formulas by a spreadsheet.
- UTF-16 files, old Mac line endings and a byte order mark passed to the API.

### Changed

- `--strict` also fails when a file was skipped.
