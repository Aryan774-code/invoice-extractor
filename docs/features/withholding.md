# Withholding tax and reverse charge

Two things an invoice can say about tax that are not a tax line:

- **Withholding.** The customer keeps part of the payment back and pays it to
  the tax office: TDS in India, withholding tax or WHT elsewhere, backup
  withholding in the United States. The invoice shows it as a deduction.
- **Reverse charge.** A note says that the customer, not the vendor, accounts
  for the VAT or GST. The invoice then charges no tax, or shows the tax for
  information without adding it.

Both are read from text invoices and PDFs with a text layer, in English.
There is no new command and no new option: the fields appear in the JSON
output, and the totals check takes them into account.

## The fields

Six keys are added to an invoice in the JSON output (`--format json` and
`--json`). They are present, all six together, only when the document has a
withholding line or a reverse-charge note. An invoice with neither looks
exactly as it did in 0.4.0. In Python they are attributes of `Invoice` and
always exist, `None` when not found.

| Key | Python attribute | Type | Meaning |
|---|---|---|---|
| `withholding` | `withholding` | number or null | Amount withheld, without a sign. The sum, if there are several lines |
| `withholding_rate_percent` | `withholding_rate` | number or null | Its rate, when there is exactly one withholding line that states one |
| `withholding_label` | `withholding_label` | string or null | The name as written: `TDS`, `Withholding tax`, `WHT`. Several names are joined with ` + ` |
| `withholding_base` | `withholding_base` | number or null | The amount it was computed on, when the line states it (`TDS @ 10% on 55,000.00`) and there is one line |
| `amount_payable` | `amount_payable` | number or null | What the document says is left to pay after the withholding. Never computed |
| `reverse_charge` | `reverse_charge` | true, false or null | true: a note says it applies. false: the document says it does not (`Reverse Charge: No`). null: nothing is said |

The existing fields keep their meaning:

- `tax` and `taxes` hold the tax the invoice charges. A withholding is never
  part of them.
- `total` is still the amount on the line labelled as the total. Where the
  withholding stands decides what that is:
  - deducted **below** the total (`Total`, then `Less: TDS`, then `Net
    payable`): `total` is the amount before withholding and `amount_payable`
    is the "Net payable" line;
  - deducted **above** the total (`Subtotal`, `Withholding tax`, `Total`):
    `total` is already less the withholding, and `amount_payable` equals it.

  So `amount_payable == total` tells a program that the total is net.
- `amount_payable` comes from a line below the first withholding line that
  starts with "Net payable", "Net amount payable/receivable/due", "Amount
  payable/receivable/due", "Amount to pay", "Total payable/receivable/due",
  "Payable amount", or "Net/Total/Amount ... after TDS/withholding/WHT/
  deduction". "Balance due" is not used, because it is what remains after
  payments, and payments are not read.

They are in `schema/invoice.schema.json` and `schema/batch.schema.json`, where
they are the only invoice keys that are not required. The CSV output is
unchanged: it has no columns for them.

## Example

The end of `samples/withholding/invoices/meghdoot-MC-2026-0412.txt`, which
also has a header line `Reverse Charge : No`:

```text
Taxable Value                                                     1,22,500.00
Add: CGST @ 9%                                                      11,025.00
Add: SGST @ 9%                                                      11,025.00
Invoice Total                                                 Rs. 1,44,550.00
Less: TDS u/s 194J @ 10%                                            12,250.00
Net Payable                                                   Rs. 1,32,300.00
```

`invoice-extract samples/withholding/invoices/meghdoot-MC-2026-0412.txt`
prints the invoice as before (exit status 0), and it ends with:

```text
    "subtotal": 122500.0,
    "discount": null,
    "shipping": null,
    "tax": 22050.0,
    "tax_rate_percent": null,
    "tax_inclusive": false,
    "taxes": [
      {
        "label": "CGST",
        "rate_percent": 9.0,
        "taxable_amount": null,
        "amount": 11025.0
      },
      {
        "label": "SGST",
        "rate_percent": 9.0,
        "taxable_amount": null,
        "amount": 11025.0
      }
    ],
    "rounding": null,
    "total": 144550.0,
    "warnings": [],
    "withholding": 12250.0,
    "withholding_rate_percent": 10.0,
    "withholding_label": "TDS",
    "withholding_base": null,
    "amount_payable": 132300.0,
    "reverse_charge": false
  }
]
```

`samples/withholding/invoices/stonegate-SG-1054.txt` shows VAT of 500.00 for
information, has a total of 2,500.00 and the note "Reverse charge: customer to
pay the VAT to HMRC." Its output ends with:

```text
    "total": 2500.0,
    "warnings": [],
    "withholding": null,
    "withholding_rate_percent": null,
    "withholding_label": null,
    "withholding_base": null,
    "amount_payable": null,
    "reverse_charge": true
  }
]
```

With the "Net Payable" of the first sample changed to 1,32,000.00,
`invoice-extract wrong-net.txt --strict` writes this to standard error and
exits with status 1:

```text
warning: wrong-net.txt: amount payable 132000.00 does not match the total 144550.00 less withholding 12250.00 (132300.00)
1 invoice(s) processed, 1 with warnings
```

## What is recognised

A withholding line starts with one of these names, optionally after "Less",
"Less:", "Deduct", "Minus", "(-)" or a rate ("Less 5% WHT"):

- `TDS`, `T.D.S.`, `Tax deducted at source`, `Tax deducted at source (TDS)`
- `Withholding`, `Withholding tax`, `Withholding VAT`, `Withholding GST`,
  `Backup withholding`
- `Tax withheld`, `VAT withheld`, `GST withheld`, also after "income",
  "federal", "state", "sales", "service", "advance" or "corporate"
  (`Income tax withheld`, `Sales tax withheld`)
- `WHT`

The amount must end the line. Between the name and the amount there may be a
column gap, a colon or an equals sign with up to six words, or up to three
words without one (`TDS u/s 194J @ 10% 12,250.00`). That keeps a sentence
such as "Withholding tax of 10% applies to all payments above 50,000.00" from
being read as an amount. A name followed by "certificate", "no.", "ID",
"number", "agent", "exempt" and similar is not a withholding line, and the
number of a section (`TDS under section 194`) is not an amount.

A line repeated with the same name and amount, as in a summary, counts once.
Lines that name different parts both count: `TDS CGST 10.00` and
`TDS SGST 10.00`, or `TDS u/s 194C` and `TDS u/s 194J`.

In an item table without quantities or unit prices, a row such as
"TDS return filing   500.00" is an item. It is a withholding line if it says
"Less", has a rate or a minus sign, or if the name is followed by a word such as
"on", "under", "for" or "deducted", or by nothing.

A reverse-charge note is, anywhere in the document, item rows included:
"reverse charge", "reverse-charge", "reverse charged", `RCM` in capitals, a
phrase such as "VAT to be accounted for by the recipient" or "GST payable by
the customer", or "customer is liable for the VAT". It is read as *does not
apply* when it is answered or denied on the same line: `Reverse Charge: No`,
`Reverse charge (Y/N): N`, "not applicable", "does not apply", "not subject to
reverse charge". An answer (`Yes` or `No`) wins over a mention elsewhere in
the document; the first answer counts. Another field may follow the answer on
the line (`Reverse Charge : No      Place of Supply : Delhi`). In "Reverse
charge: No VAT charged" the "No" belongs to the VAT and is not an answer.

Many Indian invoices have a line for the amount of that tax. `GST Payable on
Reverse Charge   0.00` (also `0`, `Nil` or `-`) means that it *does not apply*,
unless another line says that it does; with another amount it applies. The same
holds for `Tax payable under reverse charge` and `Amount of Tax Subject to
Reverse Charge`. `VAT reverse charge   0.00` is different: the VAT is zero
because the reverse charge applies.

## Validation

The check of the totals now accepts:

- a total that is the expected sum less the withholding;
- under reverse charge, a total that does not contain the tax shown.

New warnings, which like all warnings make `--strict` exit with status 1:

| Warning | When |
|---|---|
| `withholding 150.00 does not match 10% of 1000.00 (100.00)` | One withholding line states a rate, and the amount is not that rate of the stated base, or without one of the amount before tax, the amount with tax, or the subtotal |
| `amount payable 1180.00 does not match the total 1180.00 less withholding 100.00 (1080.00)` | The total is the amount before withholding and the "Net payable" line is not the total less the withholding |
| `amount payable ... does not match the total ..., which is already less withholding ...` | The total is already net and the amount payable differs from it |
| `the total 1100.00 is neither 1180.00 nor that less withholding 100.00 (1080.00)` | Follows "totals do not add up" when a withholding is present and the total fits neither way |
| `reverse charge is noted, but tax 200.00 is added to the total` | A reverse-charge note, and the total contains the tax anyway |
| `withholding has more than 15 digits and is probably not an amount` | As for the other amounts; also for `amount payable` |
| `could not read the amount '1,2345.00' in 'Less: TDS @ 10% 1,2345.00'` | The amount on a withholding line is not a number |

Tolerances: sums may be off by one minor unit of the currency, as elsewhere.
A withholding may differ from its rate by up to one whole unit of the
currency (1.00), because it is often rounded to a whole rupee or dollar.

Exit codes are unchanged: 0, 1 (warnings under `--strict`), 2, 3 and 4 keep
their meaning.

## Samples

`samples/withholding/invoices` has eight synthetic invoices with hand-written
answers in `samples/withholding/expected` (the 15 fields of the other sets
plus the six above): five with withholding (INR, USD, PKR, AUD), three with a
reverse-charge note (EUR, GBP, INR, one of them with both), one that answers
"Reverse Charge: No". The answers were written before the extractor was run
on the samples. Scored against them:

- 0.4.0, which knows none of the six fields: 139 of 168 fields. Of the 120
  fields that 0.4.0 has, 119 were right; four invoices had a "does not add
  up" warning.
- this version, first run, nothing changed afterwards: 168 of 168, no
  warnings.

That is not an estimate of accuracy. The samples and the code were written by
the same author in one sitting, and the layouts are the ones the code was
designed for. They are not part of `scripts/measure_accuracy.py` and of the
figures in [accuracy.md](../accuracy.md).

## Limits

- English only. "Retención IRPF", "Ritenuta d'acconto", "Quellensteuer" and
  other names are not recognised, with or without a `--language` option.
- A withholding that is mentioned without an amount ("TDS @ 10% will be
  deducted") is not recorded, not even its rate.
- With several withholding lines only the sum and the joined names are kept;
  the rate and base are null and the rate is not checked.
- TCS (tax collected at source), which is added to the total, is not read.
- Payments are not read. An invoice with an advance payment and a withholding
  gets an "amount payable ... does not match" warning when its "Amount due"
  also takes the payment off.
- A withholding on part of an invoice (labour only) without a stated base gets
  a "does not match 10% of ..." warning.
- In a table without quantities, a withholding line with none of those signs and
  another word after its name ("WHT Nigeria   50.00") is read as an item.
- `CGST TDS`, with the tax before the name, is not recognised; `TDS CGST` is.
- A line in the totals area that starts with a word such as "TDS" and ends in
  an amount is taken for a withholding line whatever stands between them, if
  it is short ("TDS Logistics handling   25.00").
- An invoice with some items under reverse charge and tax charged on others
  gets the "reverse charge is noted, but tax ... is added" warning.
- No tax identifier (PAN, TAN, VAT number) is read or checked.
