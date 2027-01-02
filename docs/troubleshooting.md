# Troubleshooting

The messages a new user is most likely to see, and what to do about each.

## Installing and starting

**`invoice-extract: command not found`** (or "not recognized" on Windows).
The virtual environment is not active, or the package is not installed in it.
Activate it (`.venv\Scripts\activate` on Windows, `source .venv/bin/activate`
elsewhere) and install again. `python -m invoice_extractor` works wherever the
package is installed, without the console script.

**`pip install invoice-extractor` installed something else, or nothing.**
This project is not on PyPI. Install the wheel from the
[Releases page](https://github.com/Aryan774-code/invoice-extractor/releases)
or use a clone: `pip install -e ".[dev]"`.

**`requires a different Python`.** Python 3.11 or newer is needed.

## Reading files

**`skipped (PDF support needs pdfplumber; run: pip install pdfplumber)`.**
Reading PDFs is optional. Run the command shown, inside the same environment.

**`the file contains no text; scanned pages need OCR`.** The PDF is a picture
of an invoice. There is no OCR in this tool. Run the file through an OCR
program first and extract the resulting text or searchable PDF.

**`skipped (not a readable PDF: ...)`.** The file is damaged, encrypted, or
not a PDF at all despite its name.

**`skipped (unsupported file type: ...)`.** Only `.txt`, `.text` and `.pdf`
are read. Export a Word or Excel invoice to PDF or text first.

**`skipped (the file is 3.1 MB; the limit is 2.0 MB)`** (in bytes when the
figures are small or would look the same). Invoices are small,
so a large file is usually something else. If it really is an invoice, raise
the limit with `--max-bytes 5000000`, or switch it off with `--max-bytes 0`.

**`error: no invoices could be read from ...`.** Every file was skipped, or
the folder has no `.txt`, `.text` or `.pdf` file directly inside it.
Sub-folders are not searched. The lines above the error say why each file
was skipped.

**`error: --out ... is one of the input files and would be overwritten`** or
**`... is inside the input folder and would be read as an invoice by the next
run`.** Write the output to another folder, or give it a suffix such as
`.csv` or `.json`.

**Strange characters such as `â‚¬` in the output.** The text file is in an
encoding other than UTF-8, UTF-16 with a byte order mark, or Windows-1252.
Save it as UTF-8. On Windows, prefer `--out result.json` to `> result.json`:
PowerShell re-encodes redirected output.

## Results that look wrong

**`invoice_date is ambiguous; read as 2026-12-05 (month/day order)`.** The
date is written `12/05/2026`. If your invoices put the day first, add
`--dayfirst`. The warning stays either way, because the tool cannot know.

**`totals do not add up: ...`.** The message shows the sum it tried. Either
the invoice is wrong, or a line was missed: compare the parts in the message
with the invoice. Common causes are a withholding line written in a way the tool does not
know (see [features/withholding.md](features/withholding.md)), a
discount line that does not start with "Discount", or a tax line with a name
the tool does not know.

**`'1.234' is ambiguous; read as 1.234 (decimal point), not 1234`.** A single
point followed by three digits can be either. It is read as a decimal point
unless the document clearly uses decimal commas, the row only adds up the
other way, or the currency has no decimals. Check that value by hand.

**`due_date could not be read: "15 Januar 2027" is not a date in a known format`.**
The label was found, but not a date behind it. The formats are in
[formats.md](formats.md#number-and-date-formats); month names are read in English only.

**`due_date is not a date but payment terms: "Net 30"`.** The document gives no due
date. `due_date` stays empty; the tool does not work it out from the terms.

**`item table column(s) not recognised and ignored: 'Weeks'`.** The header
uses a name the tool does not know, so quantity or unit price may be missing
on those rows. The amounts and totals are still read.

**`could not parse item row: ...`.** A line inside the table is neither a
row nor a wrapped description. It is left out; the rows-against-subtotal
check will tell you if it mattered.

**`item row ... does not match the table columns; only the description and the amount ... were read`.**
The quantity and the price of that row are still in its description. The cause is often
a price for another unit (`2.00/100`) or a word in a number column.

**`document type is uncertain: the header names both an invoice and a credit note; read as an invoice`.**
The header has no title `INVOICE` or `CREDIT NOTE`, and the numbers of both. If it is a
credit note, its type and number are wrong here.

**`no line items found`.** The table needs a header line with a name for the
description column (Description, Item, Service, Details, Particulars) and one
for the amount (Amount, Total, Price, Value).

**`invoice number not found`, `vendor not found`, `currency not found`.**
The label is not one of those in [formats.md](formats.md). The vendor is
taken from the first line of the header when there is no `From:` line, and stays
empty when that line is a label with a value such as `Contract Ref: C-12` or a heading such as
`Remit To`. The currency needs a symbol or an ISO code next to an amount. Neither is used when it is in
doubt: a slogan in the first line is not taken for the vendor, and a `$` in the totals with
`CAD` only in a remark is not taken for either dollar.

**`invoice date ... is in the future`.** The check uses this machine's clock.

**A field is simply wrong and nothing warns.** That happens: this is a set of
heuristics, measured only on synthetic invoices (see
[accuracy.md](accuracy.md)). Please open an issue with a made-up invoice that
shows the layout. Do not attach a real one.

## Still stuck

Run with `--format json` and read the `warnings` list of the invoice; then
see [reference.md](reference.md) for limits and exit codes.
