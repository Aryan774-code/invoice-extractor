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
