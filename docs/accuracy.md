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
python scripts/measure_accuracy.py --holdout  # held-out set
python scripts/measure_accuracy.py --json     # the same numbers as JSON
```

## The two sets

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

**Held-out set**: `samples/holdout`, 8 invoices, written after the fixes
below were finished. Nothing in the code was changed because of it, and its
wrong fields are left wrong on purpose.

## Results

| Field | Main set, 0.2.0 code | Main set, 0.3.0 | Held-out set, 0.3.0 |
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

Result for version 0.3.0: 495 of 495 fields correct (100.0%) over 33 bundled
samples, and 116 of 120 fields correct (96.7%) over 8 held-out samples.

On the 21 samples that were new in this round, the 0.2.0 code got 308 of 315
fields right (97.8%); on the twelve older ones 177 of 180, as published then.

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

## What is still wrong in the held-out set

| Sample | Wrong | Why |
| --- | --- | --- |
| juniper-slate | `discount` | the line reads "Less: courtesy discount"; a discount line must start with "Discount". The invoice gets a "totals do not add up" warning |
| kitayama | `tax`, `taxes` | the included tax is written in brackets, "(Consumption tax 10% ¥18,000)". Nothing warns about it |
| wrenfield | `line_items` | the columns are headed "Weeks" and "Rate/week", which are not known names, so quantity and unit price are not read. A warning names the two columns |

A test keeps every number on this page and in the README equal to what the
script measures, and pins the list of wrong fields.
