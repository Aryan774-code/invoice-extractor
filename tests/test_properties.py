"""Property-based tests (hypothesis) for the pure functions.

The profile is registered in ``conftest.py``: derandomised, no deadline, 200
examples. A failure found here becomes an ordinary test with the failing input
written out; those are at the bottom of this file.
"""

from __future__ import annotations

import csv
import io
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from invoice_extractor import extract_invoice
from invoice_extractor.amounts import NumberStyle, detect_currency, detect_style, parse_amount
from invoice_extractor.dates import parse_date, strip_dates
from invoice_extractor.export import CSV_COLUMNS, to_csv, to_json
from invoice_extractor.models import Invoice, LineItem, TaxLine
from invoice_extractor.validate import validate_invoice

from .conftest import TODAY

CENT = Decimal("0.01")

# --- amounts -------------------------------------------------------------------------


def _group(digits: str, separator: str) -> str:
    """Group ``digits`` in threes from the right: the slow, obvious way."""
    parts = []
    while len(digits) > 3:
        parts.insert(0, digits[-3:])
        digits = digits[:-3]
    return separator.join([digits, *parts])


def _group_indian(digits: str) -> str:
    """Group as lakhs and crores: the last three digits, then twos."""
    if len(digits) <= 3:
        return digits
    head, last = digits[:-3], digits[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    return ",".join([head, *parts, last])


def _write(value: Decimal, style: str) -> str:
    """Write a non-negative amount with two decimals in one of the supported styles."""
    whole, cents = f"{value:.2f}".split(".")
    if style == "plain":
        return f"{whole}.{cents}"
    if style == "us":
        return f"{_group(whole, ',')}.{cents}"
    if style == "continental":
        return f"{_group(whole, '.')},{cents}"
    if style == "swiss":
        return f"{_group(whole, chr(39))}.{cents}"
    if style == "indian":
        return f"{_group_indian(whole)}.{cents}"
    if style == "decimal comma":
        return f"{whole},{cents}"
    separator = {"space": " ", "no-break space": "\u00a0", "narrow space": "\u202f"}[style]
    return f"{_group(whole, separator)},{cents}"


STYLES = ("plain", "us", "continental", "swiss", "indian", "decimal comma", "space", "no-break space", "narrow space")
amounts = st.decimals(min_value=0, max_value=Decimal("999999999999.99"), places=2)
whole_amounts = st.integers(min_value=0, max_value=10**12)
signs = st.sampled_from(["{}", "-{}", "{}-", "({})", "\u2212{}"])
wrappers = st.sampled_from(["{}", "${}", "\u20ac {}", "{} EUR", "Rs. {}", "\u00a3{}", "{} \u20ac", "CHF {}", "\u20b9{}", "  {}  "])


def _signed(number: str, sign: str, wrapper: str, outside: bool) -> str:
    """Put the sign next to the number, or around the currency as well ("-$5.00", "($5.00)").

    A trailing minus always touches the number: "5.00- EUR", never "5.00 EUR-".
    """
    if outside and sign != "{}-":
        return sign.format(wrapper.format(number).strip())
    return wrapper.format(sign.format(number))


@pytest.mark.parametrize("style", STYLES)
@given(value=amounts, sign=signs, wrapper=wrappers, outside=st.booleans())
def test_an_amount_written_in_any_style_is_read_back(
    style: str, value: Decimal, sign: str, wrapper: str, outside: bool
) -> None:
    text = _signed(_write(value, style), sign, wrapper, outside)
    expected = -value if sign != "{}" else value
    assert parse_amount(text) == expected, text


@given(value=whole_amounts, sign=signs)
def test_whole_amounts_with_thousands_separators_are_read_back(value: int, sign: str) -> None:
    digits = str(value)
    expected = Decimal(-value if sign != "{}" else value)
    assert parse_amount(sign.format(_group(digits, ","))) == expected
    assert parse_amount(sign.format(_group_indian(digits))) == expected
    assert parse_amount(sign.format(_group(digits, "'"))) == expected
    if value >= 1000:  # a single number below 1000 has no group to recognise
        assert parse_amount(sign.format(_group(digits, " "))) == expected
    # Points group thousands when the document is known to write decimal commas.
    assert parse_amount(sign.format(_group(digits, ".")), NumberStyle(decimal_comma=True)) == expected


@given(value=st.decimals(min_value=Decimal("-999999999999999"), max_value=Decimal("999999999999999"), places=2))
def test_csv_and_json_number_formatting_round_trips(value: Decimal) -> None:
    invoice = Invoice(total=value, line_items=[LineItem("x", value)])
    row = next(csv.DictReader(io.StringIO(to_csv([invoice]))))
    assert Decimal(row["total"]) == value and parse_amount(row["total"]) == value
    assert parse_amount(row["amount"]) == value
    if abs(value) < 10**13:  # JSON numbers are floats: exact up to 15 significant digits
        assert Decimal(str(invoice.to_dict()["total"])) == value


@given(text=st.text(max_size=80))
def test_amount_functions_never_raise(text: str) -> None:
    value = parse_amount(text)
    assert value is None or isinstance(value, Decimal)
    style = detect_style(text)
    parse_amount(text, style)
    currency = detect_currency(text)
    assert currency is None or (len(currency) == 3 and currency.isupper())


@given(text=st.text(alphabet="0123456789.,' -()$\u20ac\u00a0%Rs", max_size=40))
def test_amount_parsing_never_raises_on_number_like_text(text: str) -> None:
    value = parse_amount(text)
    assert value is None or value.is_finite()


# --- dates ---------------------------------------------------------------------------

MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]  # fmt: skip
dates = st.dates(min_value=date(2000, 1, 1), max_value=date(2099, 12, 31))


def _ordinal(day: int) -> str:
    if 10 <= day % 100 <= 20:
        return f"{day}th"
    return f"{day}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(day % 10, 'th') }"


@given(value=dates, short=st.booleans(), pad=st.booleans(), upper=st.booleans(), dayfirst=st.booleans())
def test_unambiguous_date_formats_are_read_back(value: date, short: bool, pad: bool, upper: bool, dayfirst: bool) -> None:
    month = MONTHS[value.month - 1][:3] if short else MONTHS[value.month - 1]
    month = month.upper() if upper else month
    day = f"{value.day:02d}" if pad else str(value.day)
    number = f"{value.month:02d}" if pad else str(value.month)
    written = [
        value.isoformat(),
        f"{value.year}/{number}/{day}",
        f"{day} {month} {value.year}",
        f"{_ordinal(value.day)} {month} {value.year}",
        f"{day}-{month[:3]}-{value.year}",
        f"{day}/{month[:3]}/{value.year}",
        f"{day}-{month[:3]}-{value.year % 100:02d}",
        f"{month} {day}, {value.year}",
        f"{month} {_ordinal(value.day)}, {value.year}",
        f"{month} {day} {value.year}",
        f"{day}.{number}.{value.year}",
        f"{day}.{number}.{value.year % 100:02d}",
    ]
    for text in written:
        for candidate in (text, f"  {text}", f"{text} and more"):
            parsed = parse_date(candidate, dayfirst=dayfirst)
            assert parsed is not None and parsed.value == value, candidate
            assert not parsed.ambiguous, candidate
        assert strip_dates(f"on {text} we").split() == ["on", "we"], text


@given(value=dates, separator=st.sampled_from("/-"), pad=st.booleans(), dayfirst=st.booleans(), two_digit=st.booleans())
def test_numeric_dates_follow_the_dayfirst_rule(
    value: date, separator: str, pad: bool, dayfirst: bool, two_digit: bool
) -> None:
    day = f"{value.day:02d}" if pad else str(value.day)
    month = f"{value.month:02d}" if pad else str(value.month)
    year = f"{value.year % 100:02d}" if two_digit else str(value.year)
    first, second = (day, month) if dayfirst else (month, day)
    parsed = parse_date(separator.join([first, second, year]), dayfirst=dayfirst)
    assert parsed is not None and parsed.value == value
    # Only a date whose day could be a month, and differs from it, had to be guessed.
    assert parsed.ambiguous == (value.day <= 12 and value.day != value.month)
    # Written the other way round, the order is still found when the day is above 12.
    if value.day > 12:
        swapped = parse_date(separator.join([second, first, year]), dayfirst=dayfirst)
        assert swapped is not None and swapped.value == value and not swapped.ambiguous


@given(text=st.text(max_size=60), dayfirst=st.booleans())
def test_date_functions_never_raise(text: str, dayfirst: bool) -> None:
    parsed = parse_date(text, dayfirst=dayfirst)
    assert parsed is None or isinstance(parsed.value, date)
    assert isinstance(strip_dates(text), str)


@given(text=st.text(alphabet="0123456789/-. ,JanFebMarDecemberthstnd", max_size=30), dayfirst=st.booleans())
def test_date_parsing_never_raises_on_date_like_text(text: str, dayfirst: bool) -> None:
    parsed = parse_date(text, dayfirst=dayfirst)
    assert parsed is None or date(1, 1, 1) <= parsed.value <= date(9999, 12, 31)


# --- totals validation ----------------------------------------------------------------


def _round(value: Decimal, unit: Decimal) -> Decimal:
    return value.quantize(unit, rounding=ROUND_HALF_UP)


@st.composite
def consistent_invoices(draw: st.DrawFn) -> Invoice:
    """An invoice whose rows, subtotal, taxes and total follow from each other."""
    currency = draw(st.sampled_from(["USD", "EUR", "INR", "GBP", "JPY", "KRW"]))
    unit = Decimal(1) if currency in ("JPY", "KRW") else CENT
    credit = draw(st.booleans())
    sign = -1 if credit else 1
    items = []
    for number in range(draw(st.integers(1, 6))):
        quantity = Decimal(draw(st.integers(1, 500))) / draw(st.sampled_from([1, 1, 2, 4]))
        price = _round(Decimal(draw(st.integers(1, 5_000_000))) * unit, unit)
        gross = quantity * price
        rate = draw(st.sampled_from([None, None, Decimal(5), Decimal("12.5")]))
        net = gross - gross * rate / 100 if rate is not None else gross
        items.append(LineItem(f"Item {number}", sign * _round(net, unit), sign * quantity, price, discount_rate=rate))
    subtotal = sum((item.amount for item in items), Decimal(0))
    discount = _round(abs(subtotal) * draw(st.sampled_from([0, 0, 5, 10])) / 100, unit)
    shipping = _round(Decimal(draw(st.sampled_from([0, 0, 1250, 9999]))) * unit, unit)
    base = subtotal - sign * discount
    rates = draw(st.sampled_from([[], [Decimal(20)], [Decimal("8.1")], [Decimal(9), Decimal(9)], [Decimal(5), Decimal(7)]]))
    labels = ["CGST", "SGST"] if len(rates) == 2 and rates[0] == rates[1] else ["GST", "PST"]
    taxes = [TaxLine(labels[i] if len(rates) > 1 else "VAT", _round(base * rate / 100, unit), rate) for i, rate in enumerate(rates)]
    tax = sum((line.amount for line in taxes), Decimal(0))
    exact = base + shipping + tax
    rounding = draw(st.sampled_from([None, None, "nearest"]))
    rounded = _round(exact, unit * 100) - exact if rounding else None
    return Invoice(
        source="generated.txt",
        invoice_number="G-1",
        invoice_date=date(2026, 12, 1),
        due_date=date(2026, 12, 31),
        vendor="Example Vendor Ltd",
        customer="Example Corp",
        currency=currency,
        line_items=items,
        subtotal=subtotal,
        discount=discount or None,
        shipping=shipping or None,
        tax=tax if taxes else None,
        tax_rate=taxes[0].rate if len(taxes) == 1 else None,
        total=exact + (rounded or 0),
        taxes=taxes,
        document_type="credit_note" if credit else "invoice",
        rounding=rounded,
    )


@given(invoice=consistent_invoices())
def test_a_self_consistent_invoice_never_warns(invoice: Invoice) -> None:
    assert validate_invoice(invoice, today=TODAY) == []


@given(invoice=consistent_invoices(), off_by=st.integers(2, 10_000))
def test_a_total_that_is_off_is_always_reported(invoice: Invoice, off_by: int) -> None:
    unit = Decimal(1) if invoice.currency in ("JPY", "KRW") else CENT
    assert invoice.total is not None
    invoice.total += off_by * unit
    assume(invoice.total >= 0 or invoice.document_type == "credit_note")
    warnings = validate_invoice(invoice, today=TODAY)
    assert any(warning.startswith("totals do not add up") for warning in warnings), warnings


def _render(invoice: Invoice, style: str = "raw") -> str:
    """Write a generated invoice as text, in the plainest supported layout.

    ``style`` is one of ``STYLES`` for the money columns, or ``raw`` for plain decimals.
    """

    def money(value: Decimal | None) -> str:
        assert value is not None
        if style == "raw":
            return str(value)
        written = _write(abs(value), style)
        if invoice.currency in ("JPY", "KRW"):
            written = written[:-3]  # no decimals
        return f"-{written}" if value < 0 else written

    lines = [
        str(invoice.vendor),
        "Credit Note" if invoice.document_type == "credit_note" else "Invoice",
        f"{'Credit Note' if invoice.document_type == 'credit_note' else 'Invoice'} No: {invoice.invoice_number}",
        f"Invoice Date: {invoice.invoice_date}",
        f"Due Date: {invoice.due_date}",
        f"Bill To: {invoice.customer}",
        f"Currency: {invoice.currency}",
        "",
        "Description      Qty      Unit Price      Disc %      Amount",
    ]
    for item in invoice.line_items:
        rate = f"{item.discount_rate}%" if item.discount_rate is not None else "-"
        price, amount = money(item.unit_price), money(item.amount)
        lines.append(f"{item.description}      {item.quantity}      {price}      {rate}      {amount}")
    lines += ["", f"Subtotal      {money(invoice.subtotal)}"]
    if invoice.discount is not None:
        lines.append(f"Discount      {money(-invoice.discount)}")
    if invoice.shipping is not None:
        lines.append(f"Shipping      {money(invoice.shipping)}")
    lines += [f"{line.label} {line.rate}%      {money(line.amount)}" for line in invoice.taxes]
    if invoice.rounding is not None:
        lines.append(f"Round off      {money(invoice.rounding)}")
    lines.append(f"Total      {money(invoice.total)}")
    return "\n".join(lines) + "\n"


@pytest.mark.parametrize("style", ["raw", "us", "indian", "swiss", "continental", "space"])
@given(invoice=consistent_invoices(), newline=st.sampled_from(["\n", "\r\n"]))
def test_a_generated_invoice_written_as_text_is_extracted_without_warnings(
    style: str, invoice: Invoice, newline: str
) -> None:
    text = _render(invoice, style).replace("\n", newline)
    extracted = extract_invoice(text, source=invoice.source, today=TODAY)
    assert extracted.warnings == [], text
    assert extracted.to_dict() == invoice.to_dict(), text


@given(text=st.text(max_size=300))
def test_extraction_never_raises_on_arbitrary_text(text: str) -> None:
    invoice = extract_invoice(text, today=TODAY)
    assert isinstance(to_json([invoice]), str)


@given(
    lines=st.lists(
        st.text(alphabet="abTotalSubVATInvoiceDescriptionQtyAmountDue: 0123456789.,-%$|()\t/\f", max_size=60), max_size=12
    )
)
def test_extraction_never_raises_on_invoice_like_text(lines: list[str]) -> None:
    invoice = extract_invoice("\n".join(lines), today=TODAY)
    assert all(isinstance(warning, str) for warning in invoice.warnings)
    assert isinstance(to_csv([invoice]), str)


# --- CSV export -----------------------------------------------------------------------

cells = st.one_of(
    st.text(max_size=20),
    st.text(alphabet="=+-@\t\r\n '\",;0123456789A", max_size=12),
)
decimals = st.decimals(min_value=Decimal("-99999999"), max_value=Decimal("99999999"), places=2)
NUMERIC_COLUMNS = {
    "line_no", "quantity", "unit_price", "amount", "subtotal", "discount", "shipping", "tax", "tax_rate_percent",
    "total", "line_discount", "line_discount_percent", "line_tax", "line_tax_percent", "rounding",
}  # fmt: skip


@st.composite
def any_invoices(draw: st.DrawFn) -> Invoice:
    optional = st.one_of(st.none(), decimals)
    items = [
        LineItem(draw(cells), draw(decimals), draw(optional), draw(optional), draw(st.one_of(st.none(), cells)),
                 draw(optional), draw(optional), draw(optional), draw(optional))  # fmt: skip
        for _ in range(draw(st.integers(0, 4)))
    ]
    return Invoice(
        source=draw(cells),
        invoice_number=draw(st.one_of(st.none(), cells)),
        invoice_date=draw(st.one_of(st.none(), dates)),
        vendor=draw(st.one_of(st.none(), cells)),
        customer=draw(st.one_of(st.none(), cells)),
        currency=draw(st.one_of(st.none(), cells)),
        line_items=items,
        subtotal=draw(optional),
        discount=draw(optional),
        total=draw(optional),
        warnings=draw(st.lists(cells, max_size=3)),
        taxes=[TaxLine(draw(cells), draw(decimals), draw(optional)) for _ in range(draw(st.integers(0, 2)))],
        rounding=draw(optional),
    )


@given(invoices=st.lists(any_invoices(), max_size=4))
def test_csv_cells_are_formula_safe_and_rows_are_counted(invoices: list[Invoice]) -> None:
    output = to_csv(invoices)
    table = list(csv.reader(io.StringIO(output, newline="")))
    assert table[0] == CSV_COLUMNS
    assert len(table) == 1 + sum(max(1, len(invoice.line_items)) for invoice in invoices)
    for row in table[1:]:
        assert len(row) == len(CSV_COLUMNS)
        for name, cell in zip(CSV_COLUMNS, row, strict=True):
            if name in NUMERIC_COLUMNS and cell:
                Decimal(cell)  # a number, written plainly; a minus sign is fine here
                continue
            assert not cell.startswith(("=", "+", "-", "@", "\t", "\r")), (name, cell)
            assert not cell.lstrip().startswith(("=", "+", "-", "@")), (name, cell)
    # Nothing is lost: each first cell is the source, apart from the guard's quote.
    sources = [row[0] for row in table[1:]]
    expected = [invoice.source for invoice in invoices for _ in range(max(1, len(invoice.line_items)))]
    assert [cell.removeprefix("'") for cell in sources] == [text.removeprefix("'") for text in expected]


# --- regressions found by the properties above ------------------------------------------


def test_a_point_groups_thousands_in_a_currency_without_decimals() -> None:
    """Found by hypothesis: "Shipping 1.250" in a yen invoice was read as 1.25 yen, with a warning.

    Failing input: currency JPY, one row of 1 x 1 = 1, shipping 1250, total 1251,
    written with points as thousands separators.
    """
    text = (
        "Example Vendor Ltd\nInvoice\nInvoice No: G-1\nInvoice Date: 2026-12-01\nDue Date: 2026-12-31\n"
        "Bill To: Example Corp\nCurrency: JPY\n\n"
        "Description      Qty      Unit Price      Disc %      Amount\n"
        "Item 0      1      1      -      1\n\n"
        "Subtotal      1\nShipping      1.250\nTotal      1.251\n"
    )
    invoice = extract_invoice(text, today=TODAY)
    assert (invoice.shipping, invoice.total) == (Decimal("1250"), Decimal("1251"))
    assert invoice.warnings == []


def test_a_point_stays_a_decimal_point_when_the_yen_amounts_use_commas() -> None:
    text = (
        "Example Vendor Ltd\nInvoice No: G-2\nInvoice Date: 2026-12-01\nCurrency: JPY\n\n"
        "Description      Qty      Unit Price      Amount\n"
        "Copper wire (kg)      1.250      10,000      12,500\n\nTotal      12,500\n"
    )
    invoice = extract_invoice(text, today=TODAY)
    assert invoice.line_items[0].quantity == Decimal("1.250")
    assert invoice.total == Decimal("12500")
