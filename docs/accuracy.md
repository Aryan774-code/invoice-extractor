# Measured accuracy

All figures on this page come from **synthetic invoices written alongside the
tool by the same author**. The companies are invented, registration numbers
are zeros, and contact addresses use the reserved `example.com` domain. The
figures show which layouts work; they are **not** an estimate of accuracy on
real invoices, which has not been measured and will be lower.

## How it is measured

Every file in a set has a hand-written expected result with the same name.
`scripts/measure_accuracy.py` extracts each sample and compares 15 fields per
invoice: 13 single values (`document_type`, `invoice_number`, `invoice_date`,
`due_date`, `vendor`, `customer`, `currency`, `subtotal`, `discount`,
`shipping`, `tax`, `rounding`, `total`), the whole list of line items
(description, quantity, unit price and amount of every row, in order) and the
whole list of tax lines (label, rate, amount). A list counts as one field and
is wrong if any row differs. Text is compared ignoring case and repeated
spaces; numbers and dates must be equal. Warnings are not scored.

```bash
python scripts/measure_accuracy.py            # main set
python scripts/measure_accuracy.py --holdout  # first held-out set
python scripts/measure_accuracy.py --holdout2 # second held-out set
python scripts/measure_accuracy.py --json     # the same numbers as JSON
```

## The three sets

**Main set**: `samples/invoices` and `samples/expected`, 33 invoices. Twelve
date from version 0.2.0; 21 were added for 0.3.0 and labelled by hand before
any code was changed. It covers:

| Kind | Samples |
| --- | --- |
| US and other `1,234.56` formats (US, UK, Canada, Australia) | tidewater (2), pinecrest, harborview, larkspur, redwood, coppermine, quill-ink, brightleaf, marlow-finch, fernhill, northgate, thornbury, saltbush, outback, maple, brennan |
| Continental European formats (decimal comma; points, spaces or apostrophes for thousands) | kestrel-cloud, alpenblick, nordlys, azulejo, vistula, lumiere, helvetia |
| Indian formats (lakh grouping, `Rs.`, `₹`, CGST/SGST/IGST, HSN column) | deccan, sahyadri, malabar, ganges, konkan |
| Credit notes | northgate, coppermine, thornbury, ganges |
| Tables over several pages | tidewater-TL-88240 (2 pages), helvetia (2), redwood (3) |
| Several tax lines | harborview, azulejo, sahyadri, ganges, konkan, sakura, maple, deccan |
| Discounts | alpenblick, marlow-finch, pinecrest, brennan, outback, northgate, malabar (per row) |
| Round-off lines | deccan, sahyadri, konkan, helvetia |
| Currencies without decimals | hoshizora and sakura (JPY), hanbit (KRW), mekong (VND) |
| Tax included in the total | saltbush, lumiere |

**First held-out set**: `samples/holdout`, 8 invoices, written for 0.3.0
after the fixes below were finished. Nothing in the code was changed because
of it, then or since, and its wrong fields are left wrong on purpose.

**Second held-out set**: `samples/holdout2`, 20 invoices, written for 0.4.0.
The invoices and their expected answers were written from the field
definitions in [formats.md](formats.md) and committed before the extractor
was run on any of them. They were then scored once with the unchanged 0.3.0
code, and that first score is kept in
[`samples/holdout2/first-score-0.3.0.json`](../samples/holdout2/first-score-0.3.0.json).
Only after that were its wrong fields looked at and fixed, so the set is no
longer held out: from 0.4.0 on it is a regression set like the main one. See
[below](#the-second-held-out-set) for what it contains and what it cannot show.

## Results

| Field | Main set, 0.2.0 code | Main set, 0.3.0 to 0.5.1 | First held-out set, 0.3.0 to 0.5.1 |
| --- | --- | --- | --- |
| `document_type` | 33/33 | 33/33 | 8/8 |
| `invoice_number` | 33/33 | 33/33 | 8/8 |
| `invoice_date` | 33/33 | 33/33 | 8/8 |
| `due_date` | 33/33 | 33/33 | 8/8 |
| `vendor` | 33/33 | 33/33 | 8/8 |
| `customer` | 31/33 | 33/33 | 8/8 |
| `currency` | 31/33 | 33/33 | 8/8 |
| `subtotal` | 33/33 | 33/33 | 8/8 |
| `discount` | 33/33 | 33/33 | 7/8 |
| `shipping` | 33/33 | 33/33 | 8/8 |
| `tax` | 32/33 | 33/33 | 7/8 |
| `rounding` | 32/33 | 33/33 | 8/8 |
| `total` | 33/33 | 33/33 | 8/8 |
| `line_items` | 31/33 | 33/33 | 7/8 |
| `taxes` | 31/33 | 33/33 | 7/8 |
| **All fields** | **485 of 495 (98.0%)** | **495 of 495 (100.0%)** | **116 of 120 (96.7%)** |
| Samples fully correct | 25 of 33 | 33 of 33 | 5 of 8 |

Result for versions 0.3.0 to 0.5.1: 495 of 495 fields correct (100.0%) over
33 bundled samples, and 116 of 120 fields correct (96.7%) over the 8 samples
of the first held-out set. The changes of 0.4.0, 0.5.0 and 0.5.1 altered neither.

On the 21 samples that were new in this round, the 0.2.0 code got 308 of 315
fields right (97.8%); on the twelve older ones 177 of 180, as published then.

## The second held-out set

Twenty invoices from invented companies: US, UK, Irish, Canadian (GST and
QST), Australian and New Zealand layouts, three continental European ones
(Norwegian kroner with spaces, Portuguese and German decimal commas), Swiss
francs with apostrophes, two Indian GST invoices with lakh grouping, yen and
won, two credit notes, a pipe table, a table over two pages, wrapped
descriptions, a table with only descriptions and amounts, a header whose
labels stand in one row with the values below, and an invoice with a deposit
and a balance.

| | Fields correct | Samples fully correct |
| --- | --- | --- |
| First score, 0.3.0 code, before anything was changed | 297 of 300 (99.0%) | 18 of 20 |
| After the two fixes it led to, 0.4.0 (**not independent**: the fixes were made for these files) | 300 of 300 (100.0%) | 20 of 20 |

The first row is the only independent measurement on this page besides the
first held-out set. The three wrong fields:

| Sample | Wrong with 0.3.0 | Fix in 0.4.0 |
| --- | --- | --- |
| fjordline | `total` | "Amount to pay" (and "Amount to be paid") is a total label, of the same rank as "Amount due" |
| fjordline | `currency` | `Amount to pay NOK 21 771,25`: a code after a totals label of up to three words counts |
| lindenhof | `currency` | `Total credit EUR 2.152,12`: the same rule |

What the 99.0% does and does not say:

- It is 20 invoices, so one wrong field moves it by a third of a point. With
  18 of 20 samples fully correct, the share of fully correct invoices could
  plausibly lie anywhere from about 70% to 97%.
- The invoices were written by the same author as the tool (an AI model, in
  one sitting), after reading [formats.md](formats.md) and the earlier
  samples. They avoid what the documentation says is not supported: other
  languages, OCR, several invoices in a file, withholding tax, and numeric
  dates that could be read both ways. An invoice written by someone who has
  never seen the tool would be harder.
- They are plain text with aligned columns. PDF text, which loses alignment,
  is not in any set.
- It therefore says that layouts of this kind were read well before any
  tuning. It is still not an estimate for real invoices, which has not been
  measured and will be lower.

## Why the main set's 100% is not the number to quote

The ten wrong fields of the first column led to nine fixes, so the second
column is a tuned result. It says the layouts in the set work and it will
catch a regression; it says nothing about a layout that is not in the set.

| Sample | Wrong with 0.2.0 | Fix in 0.3.0 |
| --- | --- | --- |
| hoshizora | `tax`, `taxes` | "Consumption tax" is a tax name |
| quill-ink | `customer` | a bare `To:` is used when no other customer label exists |
| konkan | `customer` | `Buyer` is a customer label |
| ganges | `currency` | `Rs.` before a negative amount counts |
| nordlys | `currency` | `Total NOK 51 000,63`: a code between a money word and its amount counts |
| maple | `taxes` | `GST/HST No: ...` is a registration number, not a tax of 0 |
| mekong | `line_items` | a row that only adds up with points as thousands (`2.000 x 12.500 = 25.000.000`) is read that way |
| sahyadri | `rounding` | `Round off (-) 0.84` is negative |
| sahyadri | `line_items` | "Description of Goods" is the description column |

## What is still wrong in the first held-out set

| Sample | Wrong | Why |
| --- | --- | --- |
| juniper-slate | `discount` | the line reads "Less: courtesy discount"; a discount line must start with "Discount". The invoice gets a "totals do not add up" warning |
| kitayama | `tax`, `taxes` | the included tax is written in brackets, "(Consumption tax 10% ¥18,000)". Nothing warns about it |
| wrenfield | `line_items` | the columns are headed "Weeks" and "Rate/week", which are not known names, so quantity and unit price are not read. A warning names the two columns |

A test keeps every number on this page and in the README equal to what the
script measures (and, for the first score of the second held-out set, to the
recorded file), and pins the list of wrong fields.
