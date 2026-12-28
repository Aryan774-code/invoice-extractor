# Changelog

## Unreleased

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
