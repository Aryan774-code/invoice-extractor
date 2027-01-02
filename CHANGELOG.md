# Changelog

## 0.5.9 - 2027-01-02

The same as 0.5.8, but faster with long files. Every value, warning and exit code is as in
0.5.8, which has a tag but no package: its release stopped at a speed test.

### Fixed

- **Files with very many blank lines or page breaks were slow to read**, and slower still in
  0.5.8. Every blank line was compared with all labels of the totals about a dozen times. Blank
  lines are now skipped there: 300,000 page breaks take about 40% less time than in 0.5.7.

## 0.5.8 - 2027-01-02

Corrections from a review of 0.5.7. Most of these values were wrong without a warning. The
output of every bundled sample is unchanged.

### Fixed

- **The currency now follows one order of evidence**, written down in
  `docs/formats.md`: the totals, what the invoice states, the
  header of the item table, the amounts in the rows, and remarks last. This corrects:
  - an item such as `CAD drafting` below another row, or `2 CAD drawings`, which made an
    invoice in US dollars Canadian;
  - rows in `A$` or `C$` with a bare `$` at the totals, which gave USD;
  - `Total: $100.00 (CAD)`, which gave USD;
  - the column header `Amount AUD`, which was not read;
  - `All amounts in GBP`, which lost to `USD 120.00` inside a description;
  - `Net payable AED 100.00` and `Amount to be paid`, which were read as the total but not
    for the currency;
  - `Account currency: EUR` in the bank details, which overrode the amounts.
- **The street became the vendor** when the title carries the number: `INVOICE No. 10
  Brook Farm Shop` above `12 High Street`. A line of an address is no longer used as the
  vendor, also not `Unit 4, Dock Road` or `Whitby YO21 3PU` below a greeting.
- **`Payment due by 16 December 2026` gave no due date.** `by`, `before`, `on`, `on or
  before` and `no later than` are now understood after every due label.
- **`Billing Address` and `Invoice Address` gave no customer.** They are used when no other
  label names one, and not when the vendor stands there.
- **The total was taken from the converted amount** in `Total CAD 100.00 (approx. USD
  73.00)` and `Total £100.00 (€115.00)`. The same holds for tax and the other lines of the
  totals.
- **The total was the tax inside it** in `Total $300.00 (includes GST $27.27)`, `Total
  £300.00 (including £50.00 VAT)` and the like. The amount before is now the total, and the
  tax goes to `tax`, with `tax_inclusive`, when there is no tax line and the sums agree.
- **Currencies stated by name were ignored**: `All prices in Australian dollars`, `Amounts in
  Swiss francs`. With `$` amounts the result was USD. `CAN$` is now known as well, and
  `CDN$` also in such a sentence.

### Changes to existing output

- `currency`, `vendor`, `customer`, `due_date` and the totals change in the cases above.
- `currency` is now `null`, with the warning "currency not found", in some cases where it was
  a guess. They are listed in `docs/formats.md`. Examples: only a
  description, a wire fee or an accepted amount names a currency, or the invoice states
  one and its rows have another.
- `vendor` is `null`, with the warning "vendor not found", when the first line of the header
  is an address.
- `Delivery is due by ...`, `Reminder due on ...` and `Save 2% if you pay by ...` are no
  longer the due date, nor is the date in `Pay by 10 December 2026 and save 2%`.

### Documentation

- The README said that every missing field gives a warning. A missing customer or due date
  does not, and that stays so.

## 0.5.7 - 2027-01-02

Two corrections of values that were wrong without a warning. The output of every bundled
sample is unchanged.

### Fixed

- **A greeting or a note in the first line became the vendor**: `Thank you for your
  order!`, `Subject to Pune Jurisdiction`, `|| Shree Ganesh ||`. Such lines are now
  skipped and the name below is used. Companies named like that, such as "Thank You
  Gifts", "Welcome Break" or "Shree Ganesh Traders", are still found.
- **US dollars in a remark made a Canadian invoice one in US dollars.** `Total $50.00
  CAD` with "USD 10" and "USD 5" below it gave USD. It also happened the other way round,
  with `CAD` in the remarks of an invoice in US dollars. The totals now decide first, then
  the rest of the invoice, and its remarks last.

### Changes to existing output

- `vendor` and `currency` change in the cases above.
- `vendor` is `null`, with the warning "vendor not found", when the first line is a slogan
  ("Quality you can trust"), an invocation that could be the name of a shop ("Jai Shree
  Ram"), or when only an address or the customer follows a greeting.
- `currency` is `null`, with the warning "currency not found", when the totals have a bare
  `$` and only a remark about another amount names a currency (`Late fee CAD 20`), and when
  there is one total in each of two currencies and nothing tells which counts.

## 0.5.6 - 2027-01-02

Corrections from a review of the earlier versions. Most of these values were wrong
without a warning. The output of every bundled sample is unchanged.

### Fixed

- **Canadian, Australian and other dollars still became US dollars** in some
  places: `Total CAD: $50.00`, `Total SGD    $50.00`, `Total ($CAD) $50.00`,
  `Total    $50.00 CDN`, and `Total AU$50.00` when the rows have a bare `$`.
- **A credit note with its title on the right was read as an invoice**, with the
  number of the invoice it corrects. That is the usual place beside the name of the
  company. A `Credit Note No: CN-9` beside the number of an invoice is still a
  reference, and nothing on a page with the title `INVOICE` changes its type.
- **Copy marks, stamps and titles became the vendor**: `ORIGINAL FOR RECIPIENT`,
  `DUPLICATE`, `PAID`, `CASH INVOICE`, `RETAIL / TAX INVOICE`, `RECEIPT`. They are
  now skipped and the name below is used.
- **Headings became names.** `Remit to`, `Bill From` and `Sold By` gave a vendor of
  that name, and `Customer      Salesperson` gave the customer "Salesperson". `Bill
  From`, `Invoice from`, `Service provider` and, for a company, `Sold by` are now
  labels of the vendor.
- **The first date on the page was used**: `Statement Date` or `Receipt Date` above
  `Date`, `PO Issue Date`, `Permit issued` or `Last Invoice Date` above `Invoice
  Date`, and `Previous balance due`, `Deposit due` or `Next service due` above `Due
  Date`. The exact label now comes first.
- **`GST Payable on Reverse Charge   0.00` was read as "reverse charge applies".**
  Right invoices got a warning, and a total without its tax got none. Zero, `Nil` and
  `-` now mean that it does not apply.
- **A code in the tax column moved the quantity and the price into the description**:
  `T1`, `S`, `GST`, `Exempt`, `No VAT`. Such rows are now read in full. So are
  quantities and prices with a unit (`10 kg`, `2.00/kg`, `50.00 per week`) and, in a
  PDF, a `Unit` column beside `Rate`, if quantity x unit price gives the amount.

### Changes to existing output

- `currency`, `document_type`, `invoice_number`, `vendor`, `customer`, `invoice_date`,
  `due_date`, `reverse_charge` and the line items change in the cases above.
- `vendor` and `invoice_date` can be `null`, with the warning "... not found", where a
  wrong value was given: when the header has only a heading such as `Remit to`, and
  when the only date is that of another paper. `due_date` can be `null`, without a
  warning as before, when only something else is due.
- Two kinds of documents get a new warning, so with `--strict` the exit code is then
  non-zero: a row whose quantity and price are left in its description, and a header
  without a title that names an invoice and then a credit note.

## 0.5.5 - 2027-01-02

Corrections to what was read wrongly without a warning. The first one was new in
0.5.4. The output of every bundled sample is unchanged.

### Fixed

- **The beginning of a label became a name.** This was new in 0.5.4. `Date of issue:
  9 March 2026` below the title gave the vendor "Date of", `Bank account: 5551234`
  gave "Bank", and `Account Ref: P-1` below `Bill To:` gave the customer "Account".
  What stands before a field is now a name only if it looks like one.
- **A credit note named on an invoice made the invoice one.** An item `Credit note
  CN-9`, such a line in the totals, or the remark "Credit note: issued on request"
  gave `credit_note` and the number of that credit note.
- **The vendor was a street, a label or the invoice number** when the name stood
  beside the title, below `From` or `Seller` without a colon, below `Date of issue
  January 15, 2027`, or when the number stood alone below `Invoice Number`. `To`
  without a colon is now read as well.
- **The invoice number was a house number** in `Invoice Number      45 Market Road`
  with the number in the line below.
- **The customer was the text beside `Bill To`**, such as a phone number or the name
  of the vendor, though the customer's name stood right below.
- **Canadian and Australian dollars became US dollars** when written `CAD $50.00`,
  `AUD $50.00` or `CDN $50.00`. Rows with `CAD$50.00` were not read at all.
- **One amount in another currency changed the currency of the invoice**, such as
  "a fee of USD 15" on an invoice in pounds.
- **The number of another document was used**: that of the corrected invoice on a
  credit note with `Credit No:`, `Memo No:`, `CN No:` or `Number CN-3`, and that of
  the pro-forma invoice when it stood first.
- **Numbers that are not amounts were read as tax, shipping, discount or total**:
  `GST # 123456789`, `Tax Identification Number: 12-3456789`, "Delivery within 14
  days", "Discount of 2% if paid within 10 days", "Total amount is payable within 14
  days".
- **Smaller ones.** `Customer Mobile:`, `Customer TRN:` and `Client Manager:` gave a
  customer. `Job Date`, `Pickup Date`, `Registration date` and the like gave the
  invoice date. `RE-2027 0042` and `2027 / 42` lost their second part.
- **A line with very many date labels took about five times as long as in
  0.5.3.** It no longer does.

### Changes to existing output

- `vendor`, `invoice_number` and `invoice_date` can be `null`, with the warning "...
  not found", where a wrong value was given before: when the header begins with a
  field that is not about the invoice, when only an address stands beside `Invoice
  Number`, and when the only date has a label such as `Job Date`. With `--strict` the
  exit code is then non-zero.
- `document_type` is `invoice` for documents that only mention a credit note. Their
  `invoice_number` changes with it. The title `CREDIT NOTE` below the items of a
  document that has an invoice number no longer counts either.
- `currency`, `tax`, `shipping`, `discount` and `total` change in the cases above.

## 0.5.4 - 2027-01-02

Corrections to names, numbers and dates in the header. They were wrong without a
warning in common layouts. The output of every bundled sample is unchanged.

### Fixed

- **In a PDF, the columns of the header ran together.** With `Bill To:` beside the
  dates the customer was "Harbour Ltd Invoice Date: 1 December 2026", and with
  `From:` beside `Bill To:` the vendor was "Acme Ltd Harbour Ltd". The places of the
  words on the page now tell a column from a space. Labels in a row with their
  values below are read too. The item table and the totals are read as before.
- **Part of a label became the customer**: `Customer Name: Dock Nine Ltd` gave
  "Name: Dock Nine Ltd", `BILL TO / SHIP TO` gave "/ SHIP TO", `Customer Details`
  gave "Details". Such labels are now understood for every word for a customer.
- **The date of an order became the invoice date**: `Your order 77 dated 5 October
  2026`, or `PO No: 88      Date: 5 October 2026`. The same holds for quotations,
  delivery notes, contracts and original invoices, also on a credit note. A plain
  `Date:` beside an order number still counts when the page has no other date.
- **A credit note got the number of the invoice it corrects** when its own stood
  after `Number:` or `Credit Note Ref:`.
- **A label or a title became the vendor**: `Invoice Date`, `Bill To`,
  `FINAL INVOICE`, `INVOICE FOR SERVICES`. Names such as "Final Invoice Services
  Ltd" are still names.

### Changes to existing output

- `invoice_date`, `invoice_number` and `vendor` can now be `null`, with the warning
  "... not found", where a wrong value was given before: when the only date belongs
  to another document, when a credit note names only the invoice it corrects, and
  when the document begins with a label. With `--strict` the exit code is then
  non-zero.

## 0.5.3 - 2027-01-02

The output is unchanged.

### Fixed

- **A file with thousands of blank lines in a row took very long.** 8,000 of them
  took 5 seconds, and the time grew much faster than the file. It now grows evenly
  with the size of the file, and the same file takes a fraction of a second.

## 0.5.2 - 2027-01-01

Corrections to the names and dates in the header. They were wrong without a
warning in common layouts. The output of every bundled sample is unchanged.

### Fixed

- **Labels side by side became names.** With `From:` and `Bill To:` in one line
  the vendor was "Bill To:", and with `Bill To:` beside `Invoice Number: ...` the
  customer was "Invoice Number: INV-2041". The name is now looked for in the
  column of its label, and labels are found in every column. A billing period
  (`From: 1 November 2026   To: 30 November 2026`) is not a party.
- **A credit note got the date of the invoice it corrects** when it named that
  date. `Credit Note Date` comes first now, then `Date`, and a date after
  `Original`, `Against`, `Ref` or the number of an invoice is left out.
- **A title with an addition became the vendor**: `INVOICE INV-2041`,
  `TAX INVOICE (ORIGINAL FOR RECIPIENT)`, `INVOICE - ORIGINAL`, `VAT INVOICE`.
  Names such as "Invoice Masters Ltd" are still names.
- **Some dates were not read**: with a weekday (`Friday, 15 January 2027`), with
  `of` (`15th of January 2027`) and with a two-digit year after a month name
  (`15 Jan 27`, `Jan 15, 27`).
- `Invoice No: 2026 0042` was read as `2026`.
- `Completion date`, `Check-in date` and similar labels were read as the invoice
  date, and `Attn: Jane Doe` below `Bill To:` as the customer.

### Changes to existing output

- **New warnings** for a date label with something else behind it:
  `due_date could not be read: "15 Januar 2027" is not a date in a known format` and
  `due_date is not a date but payment terms: "Net 30"`. With `--strict` they make
  the exit code non-zero, like every warning.
- `CREDIT NOTE (ORIGINAL FOR RECIPIENT)` and `CREDIT NOTE - COPY` now make the
  document a `credit_note`. It was an `invoice`.
- `invoice_date` can now be `null`, with the warning "invoice date not found", when
  the only date belongs to something else. Before, that date was given.

## 0.5.1 - 2026-12-31

Corrections to the withholding and reverse-charge reading added in 0.5.0. An
invoice that mentions neither gives the same output as before.

### Fixed

- **`Reverse Charge : No      Place of Supply : Delhi` was read as "applies".**
  An answer was only seen at the end of the line. It may now be followed by a
  column gap, punctuation or the label of another field, and "on reverse charge
  basis: No" is understood. The wrong reading also hid "totals do not add up"
  when the total was short by exactly the tax.
- **Two equal withholding lines for different taxes were counted once.**
  `TDS CGST 10.00` and `TDS SGST 10.00` are 20.00 withheld, not 10.00. The same
  holds for two sections of the law (`194C`, `194J`). A line that is repeated
  in a summary still counts once.
- **An item such as "TDS return filing" or "Withholding tax advice" ended an
  item table without quantities**, so it became a withholding and the rows below
  it were lost. 0.4.0 read such tables correctly.
- **The number of a section was read as an amount**: `TDS under section 194`
  gave 194 withheld.

## 0.5.0 - 2026-12-31

Withholding tax (such as TDS) and reverse-charge notes are read.

### Added

- Withholding tax and reverse-charge notes are read. Six new keys on an
  invoice: `withholding` (the amount, without a sign), `withholding_rate_percent`,
  `withholding_label` (`TDS`, `Withholding tax`, `WHT`, ...), `withholding_base`
  (when the line states it), `amount_payable` (the "Net payable" line, or the
  total when the withholding is taken off above it) and `reverse_charge`
  (true, false or null). They are in both schemas and in
  [docs/features/withholding.md](docs/features/withholding.md), and as
  attributes on `Invoice`. `tax`, `taxes` and `total` keep their meaning.
- Eight synthetic invoices with answers in `samples/withholding`. 0.4.0 gets
  139 of their 168 fields; this version got 168 on its first run. They were
  written together with the code and are not an accuracy figure.

### Changes to existing output

Only for a document with a withholding line or a reverse-charge note. Any
other invoice gives the same output as before, without the new keys.

- **The six keys above appear in the JSON output**, all together, when the
  document has a withholding line or a reverse-charge note. They are the only
  invoice keys the schema does not require.
- **Totals check:** a total that is the sum less the withholding is right, and
  so is, under reverse charge, a total without the tax that is shown. Such
  invoices used to get "totals do not add up".
- **New warnings:** a withholding that does not match its rate, an amount
  payable that is not the total less the withholding, and a reverse-charge
  note on an invoice whose total contains the tax. With `--strict` each makes
  the exit status 1.
- **"Tax withheld" and "Tax deducted at source" above the total are no longer
  read as a tax line** named "Tax"; `tax` and `taxes` are without them.
- **"Net amount receivable/payable/due" below a withholding line is no longer
  taken for the subtotal** when the invoice has no subtotal line.
- A withholding line directly below the item table ends the table instead of
  being read as a row.

## 0.4.0 - 2026-12-29

A documented contract for programs that run this tool, a second held-out
set, and the fixes it and a review of 0.3.0 led to.

### Added

- `--json`: one JSON object on standard output with `schema_version` (1),
  `status`, `summary`, the invoices and a `failures` list that names every
  file that could not be read, with a `kind` and a reason. Exit status 0 for
  success, 2 for bad usage, 3 for a partial result (some files failed) and 4
  for an input error (nothing could be read, or the output could not be
  written); 1 still means warnings under `--strict`. Described in
  [docs/integration.md](docs/integration.md), with examples that the tests
  run, and in `schema/batch.schema.json` (`invoice-extract --schema --json`).
- `from invoice_extractor import extract_path`: a file or folder in, a
  `BatchResult` with `invoices`, `failures`, `status` and `to_dict()` out.
- The command is also installed as `invoice-extractor`.
- A second held-out set of 20 invoices in `samples/holdout2`, labelled and
  committed before the extractor was run on it. First score with the 0.3.0
  code: 297 of 300 fields (99.0%), 18 of 20 invoices fully correct. After the
  two fixes below it is 300 of 300, which is no longer an independent figure.
  `python scripts/measure_accuracy.py --holdout2` measures it.
- A "Stability" section in the README: the tool stays at 0.x, and what
  `docs/integration.md` describes does not change within 0.4.x.

### Changes to existing output

Without `--json`, the output format and the exit codes are those of 0.3.0.
Results for the same file can differ in these cases:

- Total: "Amount to pay" and "Amount to be paid" are total labels, of the
  same rank as "Amount due". Such an invoice used to get "total not found".
- Currency: a code after a totals label of two or three words that begins
  the line (`Total credit EUR 2.152,12`, `Amount to pay NOK 21 771,25`) is
  recognised. Both gave no currency before.
- The message for a file over the size limit gives bytes when megabytes
  would say nothing: `the file is 2,000,001 bytes; the limit is 2,000,000
  bytes` used to read `the file is 2.0 MB; the limit is 2.0 MB`, and a small
  `--max-bytes` gave `0.0 MB` twice.

### Not changed

- The first held-out set still scores 116 of 120; nothing was fixed towards it.
- No OCR, no other languages, one invoice per file, no withholding tax.
- No confidence score: what the extractor is unsure about stays in `warnings`.

## 0.3.0 - 2026-12-29

A review of 0.2.0, a larger labelled sample set, property-based tests,
documentation and a release workflow.

### Changes to existing output

Read these before upgrading; results for the same file can differ from 0.2.0.

- Credit notes: only a title makes a document a credit note ("Credit Note",
  "Credit Memo", alone or with a number or date). A line such as "Credit note
  CN-9 applied  -5.00" on an invoice used to turn the invoice into a credit
  note and take CN-9 as its number.
- Round-off: "Round off (-) 0.84", "Rounded off (less) 0.84" and "Less: Round
  off 0.84" are now -0.84. They were read as +0.84, with a "totals do not add
  up" warning.
- Customer: `Buyer` is a customer label, and a bare `To: Example Corp` is used
  when no other customer label is present.
- Currency: `Rs.` before a negative amount (`Rs. -58,800.00`) and a code
  between a money word and its amount (`Total NOK 51 000,63`) are recognised.
  Both gave no currency before.
- Tax: "Consumption tax" is a tax line. "GST/HST No: 000000000" is no longer
  read as a tax of 0, and the label of a "GST/HST 13%" line is now `GST/HST`
  (was `GST`).
- Numbers: an item row that only adds up when its points group thousands
  (`2.000  12.500  25.000.000`) is read that way, without a warning. In a yen,
  won or dong invoice that does not group thousands with commas, `1.250` is
  1250 (was 1.25 with a warning).
- Item tables: "Description of Goods" (or "of Services") is the description
  column; rows under it used to lose their description. `Sr` and `Sl` are
  row-number columns and no longer give a "column not recognised" warning.
- Credit notes whose rows keep a positive quantity and a negative amount
  (`50  $4.80  ($240.00)`) no longer get a row warning.
- `--out` refuses to create a `.txt`, `.text` or `.pdf` file inside the input
  folder (exit status 2). Such a file was read as an invoice by the next run.
- The message for a PDF without `pdfplumber` now says `pip install pdfplumber`.
  It used to suggest installing this package by name from PyPI, where it is
  not published.
- A space is tried as a thousands separator for about 300,000 characters of
  alternative readings per table (was about a million) before the warning.

### Added

- 21 more synthetic sample invoices with hand-written expected results (33 in
  all): US, European and Indian formats, credit notes, tables over two and
  three pages, several tax lines, discounts, round-off, and yen, won and dong.
- A held-out set of 8 invoices in `samples/holdout`, written after the fixes
  and not fixed towards, and `scripts/measure_accuracy.py --holdout`.
- Measured accuracy (synthetic data, written alongside the tool): the 0.2.0
  code got 485 of 495 fields right on the 33 samples; 0.3.0 gets 495 of 495
  after nine fixes that the set led to, and 116 of 120 on the held-out set.
  See `docs/accuracy.md`.
- Property-based tests with `hypothesis` (a dev dependency only) for amount
  and date parsing, the totals check, extraction of generated invoices and the
  CSV export, with a fixed seed.
- Documentation: `docs/tutorial.md`, `docs/reference.md`, `docs/formats.md`,
  `docs/accuracy.md`, `docs/troubleshooting.md`, `SECURITY.md` and
  `CONTRIBUTING.md`. Tests run the documented examples and fail when a
  command-line option is missing from the reference.
- A release workflow: pushing a tag `v<version>` builds the wheel and sdist
  and attaches them to a GitHub Release.

### Fixed

- Time grew with the square of the number of repeated table headers: two
  megabytes of two-line pages took 19 seconds and now take 3.
- A megabyte of rows made only of space-separated digits takes about 3
  seconds instead of about 4. Time grows in step with the size of the input.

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
