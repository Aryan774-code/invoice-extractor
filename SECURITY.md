# Security

## Reporting a problem

Please report security problems privately, through GitHub's private
vulnerability reporting: open the
[Security tab](https://github.com/Aryan774-code/invoice-extractor/security)
of the repository and choose "Report a vulnerability". Do not open a public
issue for it, and do not attach real invoices; a made-up file that shows the
problem is enough.

This is a small project maintained in spare time. Reports are read, but there
is no guaranteed response time. Only the latest release gets fixes.

## What the tool does

`invoice-extractor` reads files you point it at and writes JSON or CSV. It
makes no network connection, runs no other program, and does not execute
anything found in a document. Reading text files needs no third-party code.

## What it protects against

- **Spreadsheet formulas.** Invoice text is untrusted. In CSV output, text
  that a spreadsheet would run as a formula (starting with `=`, `+`, `-`, `@`,
  a tab or a carriage return, also after leading whitespace) is prefixed with
  a single quote. A property-based test checks this for generated content.
- **Overwriting inputs.** `--out` refuses to replace one of the files being
  read, or to create a file that the next run would read as an invoice.
- **Oversized and hostile input.** Files over 2 MB are skipped by default,
  lines are cut at 1000 characters, very long numbers are not parsed, and the
  time taken grows in step with the size of the input. One file that cannot
  be read or processed does not stop a batch.
- **Wrong numbers passing silently**, as far as arithmetic can tell: totals,
  tax lines and rows are checked against each other and every mismatch is a
  warning. `--strict` turns warnings into a failing exit code.

## What it does not protect against

- **A forged or altered invoice whose numbers add up.** The tool checks
  arithmetic, not truth. It does not verify a vendor, a bank account, a tax
  number or a signature.
- **Wrong extraction without a warning.** The heuristics can misread a layout
  they do not know. Accuracy has only been measured on synthetic invoices; do
  not post results to a ledger without review.
- **Malicious PDFs.** PDFs are parsed by the third-party `pdfplumber` and
  `pdfminer.six` libraries, which are optional. A flaw in them is outside
  this project. The 25 x `--max-bytes` cap on PDF file size limits, but does
  not remove, the cost of a crafted PDF. If you process PDFs from strangers,
  do it in a sandbox and keep those libraries up to date.
- **Other spreadsheet tricks.** The formula guard covers the usual prefixes.
  It does not make a CSV safe for every program that may open it.
- **Confidentiality.** The output contains whatever the invoice contains,
  including names and addresses, and warnings quote parts of the input. Treat
  the output files like the invoices themselves.
- **JSON precision.** JSON amounts are floats, exact up to 15 significant
  digits. Use CSV or the library when exact decimals matter.
