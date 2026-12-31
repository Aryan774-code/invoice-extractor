# Contributing

Thanks for looking. This is a small project; bug reports with a made-up
invoice that shows the problem are the most useful contribution.

## Set-up

Python 3.11 or newer.

```bash
git clone https://github.com/Aryan774-code/invoice-extractor.git
cd invoice-extractor
python -m venv .venv
.venv\Scripts\activate          # Windows; on Linux/macOS: source .venv/bin/activate
pip install -e ".[dev,pdf]"
```

Without the `pdf` extra the PDF tests are skipped and `mypy` cannot see
`pdfplumber`.

## The checks to run

All four must pass before a change is merged. CI runs the same.

```bash
python -m pytest --cov=invoice_extractor --cov-fail-under=94
ruff check .
mypy src
python -m build && twine check dist/*
```

`HYPOTHESIS_PROFILE=quick python -m pytest` runs the property-based tests with
fewer examples while you are working.

## Rules

- **Every fix needs a test, and the test must fail first.** Write the test,
  run it against the unfixed code, see it fail for the right reason, then fix.
  A bug that a property-based test finds also gets an ordinary test with the
  failing input written out.
- **Only synthetic data.** Never commit a real invoice, a real company's
  details or a real tax or bank number. Invent the company, use zeros for
  registration numbers and `example.com` for addresses.
- **No new runtime dependencies**, and no network access, in the tool or in
  the tests.
- **Warn, do not guess.** When a value is doubtful, add a warning that says
  what was read and why. Do not raise from `extract_invoice`.
- **Think about Windows.** Pass `encoding=` to every `open`, `read_text` and
  `write_text`; accept `\r\n`; do not build paths with `/` by hand.
- **Say what changes.** Update `CHANGELOG.md` and the docs for anything a user
  can see. A new command-line option must be described in
  `docs/reference.md`, or a test fails. Do not write test counts into the docs.
- **Samples.** A new sample needs a hand-written expected result in
  `samples/expected`. Write the expected file from the invoice, not from the
  tool's output. Do not add to `samples/holdout`, and do not change code to
  make a held-out sample pass: that set only means something while it is
  left alone. If a main-set sample exposes a bug, fix the bug and update the
  numbers in `README.md` and `docs/accuracy.md`; a test compares them with
  what `scripts/measure_accuracy.py` measures.
- **Out of scope**, by decision: OCR, labels in languages other than English,
  several invoices in one file, withholding tax.

## Releases

The version lives in `src/invoice_extractor/__init__.py`. A maintainer pushes
a tag `v<version>`; the release workflow runs the whole test workflow on
the tag, stops if anything fails, checks that the tag matches the version, builds the wheel and sdist, and attaches them to a GitHub Release
with that version's changelog section as the notes. If that release was already
published by hand, the workflow leaves it as it is and only adds the files it lacks.
