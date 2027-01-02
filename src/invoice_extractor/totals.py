"""The totals block: subtotal, discount, shipping, tax lines and total."""

from __future__ import annotations

import re
from decimal import Decimal

from invoice_extractor.amounts import (
    CURRENCY_CODES,
    GROUP_MARK,
    MONEY_PATTERN,
    TOTAL_LABELS,
    NumberStyle,
    ambiguity,
    mark_plain_groups,
    names_other_currency,
    own_amount,
    parse_amount,
)
from invoice_extractor.dates import strip_dates
from invoice_extractor.models import Invoice, TaxLine

# "Net 30 days" and a bare "Net 30" are payment terms, not an amount.
_NET_TERMS = r"(?!\s+(?:\d+\s*days?\b|(?:7|10|14|15|20|21|28|30|45|60|75|90|120)\s*$|payable|due|weight))"
_SUBTOTAL = re.compile(rf"^\s*(?:sub[\s-]?total|net{_NET_TERMS}(?: amount| total)?)\b", re.IGNORECASE)

_TAX_NAME = (
    r"(?:(?:sales|state|city|county|local|service|central|integrated|value added|consumption)\s+)?(?:tax|vat|gst)"
    r"|[csi]gst|utgst|hst|pst|qst|cess"
)
#: What follows "Tax"/"VAT" on lines that do not state a tax amount: registration
#: numbers ("VAT: GB 123 4567 89"), "Tax Invoice", and services such as "Tax advice".
_NOT_A_TAX = (
    r"(?!\s*#)(?!\s*(?:id|no\.?|number|num|identif\w+|reg\w*|ref\w*|code|invoice|point|date|period|year|certificate"
    r"|office|payer\w*|authority|advi[cs]\w*|returns?|filing|consult\w*|preparation|planning)\b)"
    r"(?!\s*:?\s*(?-i:(?!Rs)[A-Z]{2})\s?\d)"
    # "VAT: CHE-000.000.000": three letters that are not a currency, then digits.
    rf"(?!\s*:?\s*(?-i:(?!{'|'.join(CURRENCY_CODES)}|TRY|PHP)[A-Z]{{3}})[\s-]?\d)"
)
#: Words before a tax name that say the tax is already inside the total.
_INCLUDED = r"(?:incl(?:\.|udes|uding|uded|usive(?:\s+of)?)?|of\s+which|thereof|contains)"
_TAX = re.compile(
    rf"^\s*(?:(?:add|plus)\s*:?\s+|(?P<incl>{_INCLUDED})\s*:?\s+)?(?:\d+(?:[.,]\d+)?\s*%\s*)?"
    # "GST/HST" is one label, so that "GST/HST No: 123" is seen as a registration number.
    rf"(?P<label>(?:{_TAX_NAME})(?:\s*/\s*(?:{_TAX_NAME}))*+){_NOT_A_TAX}\b",
    re.IGNORECASE,
)
#: "VAT included (20%)", "GST (incl.)", "Tax, already included": the same, after the name.
_INCLUDED_AFTER = re.compile(r"^[\s:,(@\d.%)-]*(?:already\s+)?incl(?:\.|uded|usive)?(?![a-z])", re.IGNORECASE)
_TAX_TOTAL = re.compile(
    r"^\s*(?:total\s+(?:sales\s+)?(?:tax|vat|gst)(?!\s+(?:invoice|incl))|(?:tax|vat|gst)\s+total)\b",
    re.IGNORECASE,
)
_SHIPPING = re.compile(
    r"^\s*(?:shipping|delivery|freight|postage)\b"
    r"(?!\s*(?:address|date|to|from|note|method|terms|time|no|number|ref\w*|contact|via|instructions?)\b)",
    re.IGNORECASE,
)
_DISCOUNT = re.compile(r"^\s*(?:total\s+)?discount\b(?!\s*code\b)", re.IGNORECASE)
#: "Round off -0.40", "Rounding 0.02", "Rounded off (+) INR 0.10". Only a sign, a
#: currency and the amount may follow, so that an item "Round off tool" is not one.
_ROUNDING = re.compile(
    r"^\s*(?:(?:add|less)\s*:?\s+)?(?:round(?:ed|ing)?[\s-]?off|rounding(?:\s+(?:adjustment|difference))?)\b"
    r"(?=(?:\s*\((?:[+-]|add|less)\))?[\s:]*(?:(?-i:[A-Z]{3})\b|Rs\.?)?[^A-Za-z]*(?:(?-i:[A-Z]{3}))?\s*$)",
    re.IGNORECASE,
)

#: A round-off whose sign is written out: "Round off (-) 0.40", "Less: Round off 0.40".
_ROUNDED_DOWN = re.compile(r"^\s*less\b|\(\s*(?:-|less)\s*\)", re.IGNORECASE)

_NET_OF_TAX = (
    r"(?:excl\w*\.?|ex\.?|before|without|net\s+of)\s*(?:of\s+)?(?:sales\s+)?(?:tax(?:es)?|vat|gst)"
)
#: A total before tax; used as the subtotal when there is no "Subtotal" line.
_TOTAL_BEFORE_TAX = re.compile(
    rf"^\s*(?:(?:invoice\s+)?total(?:\s+(?:amount|price|value))?\s*[(,-]?\s*{_NET_OF_TAX}"
    r"|total\s+net\b|(?:total\s+)?taxable\s+(?:amount|value)\b)",
    re.IGNORECASE,
)
#: "Total items: 3", "Total paid 50.00": a total, but not of this invoice.
_OTHER_TOTAL = re.compile(
    r"^\s*(?:grand\s+)?total\s+(?:(?:no\.?|number)\s+of|items?|qty|quantity|units?|hours?|hrs|days|weight"
    r"|pieces|pcs|packages|boxes|pages|lines|(?:amount\s+)?(?:paid|received)|payments?|savings?|saved)\b",
    re.IGNORECASE,
)
_TOTAL_LABELS = tuple(re.compile(rf"^\s*{label}", re.IGNORECASE) for label in TOTAL_LABELS)
_PLAIN_TOTAL = 1  #: rank of a line that just says "Total"

_PERCENT = re.compile(r"(\d+(?:[.,]\d+)?)\s*%")
_MONEY = re.compile(rf"(?<![A-Za-z0-9.,#/]){MONEY_PATTERN}(?![A-Za-z0-9])", re.IGNORECASE)
_HAS_CENTS = re.compile(r"[.,]\d{2}(?!\d)")
_TAX_BASE = re.compile(rf"\b(?:on|of)\s+(?P<base>{MONEY_PATTERN})(?=\s)", re.IGNORECASE)
#: "within 14 days", "3-5 working days": a time, not an amount.
_DURATION = re.compile(
    r"(?<![\d.,])\d{1,3}(?:\s?[-\u2013]\s?\d{1,3})?[ -]?(?:(?:business|working|calendar) )?(?:days?|weeks?|months?|hours?)\b",
    re.IGNORECASE,
)
#: A sentence that begins like a totals line: "Total amount is payable ...", "Shipping times may vary ...".
_SENTENCE = re.compile(r"\s(?:is|are|may|will|must|should|shall|can|if|within)\s")
#: After a colon, a wide gap or "is", a bare number in such a line is an amount all the same.
_AMOUNT_NEXT = re.compile(r"(?:\s{2}|[\t:]\s*|\b(?:is|are|be)\s)$")
_DETACHED_MINUS = re.compile(r"(?<=\s\s)-\s(?=\S*\d)")


def is_totals_line(line: str) -> bool:
    """Whether ``line`` starts with one of the labels of the totals block."""
    patterns = (_SUBTOTAL, _TAX, _TAX_TOTAL, _SHIPPING, _DISCOUNT, _ROUNDING, _TOTAL_BEFORE_TAX, *_TOTAL_LABELS)
    return any(pattern.match(line) for pattern in patterns)


def flatten_pipes(line: str) -> str:
    """Turn a pipe-delimited row into wide-gap columns, without the empty leading cells."""
    return line.replace("|", "   ").strip() if "|" in line else line


def _last_amount(line: str, style: NumberStyle, currency: str | None = None) -> str | None:
    """Return the right-most amount on a totals line, ignoring percentages, dates and durations.

    The same amount in another currency than ``currency`` does not count: "CAD 100.00 (approx. USD 73.00)".

    A number with cents wins over a later bare one: "115.00 EUR (3 items)". A bare
    one inside a sentence is no amount, unless it stands apart from the words.
    """
    sentence = _SENTENCE.search(line)
    line = strip_dates(_DURATION.sub(" ", _PERCENT.sub(" ", line)))
    line = _DETACHED_MINUS.sub("-", line)
    if not style.mark_groups:
        line = mark_plain_groups(line)
    line = own_amount(line)
    tokens = [
        match.group(0)
        for match in _MONEY.finditer(line)
        if not sentence or not match[0].isdigit() or _AMOUNT_NEXT.search(line[: match.start()])
    ]
    tokens = [token for token in tokens if not names_other_currency(token, currency)] or tokens
    with_cents = [token for token in tokens if _HAS_CENTS.search(token)]
    if not tokens:
        return None
    return (with_cents or tokens)[-1]


class _TaxLines:
    """Collects the tax lines and decides which of them count."""

    def __init__(self) -> None:
        self.lines: list[TaxLine] = []
        self.stated_total: Decimal | None = None
        self.inclusive = False  #: some line says its tax is part of the total

    def add(self, new: TaxLine, inclusive: bool = False) -> None:
        self.inclusive = self.inclusive or inclusive
        for known in self.lines:
            same = (known.label.lower(), known.amount) == (new.label.lower(), new.amount)
            if same and (known.rate == new.rate or known.rate is None or new.rate is None):
                known.rate = known.rate if known.rate is not None else new.rate
                return  # the same line again, for example in a tax summary
        self.lines.append(new)

    def without_summary(self) -> list[TaxLine]:
        """Drop a line that only repeats the sum of the others (GST above CGST + SGST)."""
        for line in self.lines:
            others = [other for other in self.lines if other is not line]
            if len(others) < 2 or line.amount != sum(other.amount for other in others):
                continue
            rates = [other.rate for other in others if other.rate is not None]
            if line.rate is None or (len(rates) == len(others) and line.rate == sum(rates)):
                return others
        return self.lines

    def store(self, invoice: Invoice) -> None:
        lines = self.without_summary()
        if not lines and self.stated_total is not None:
            lines = [TaxLine("Total tax", self.stated_total)]
        if not lines:
            return
        added_up = sum((line.amount for line in lines), Decimal(0))
        invoice.taxes = lines
        invoice.tax = added_up if self.stated_total is None else self.stated_total
        invoice.tax_rate = lines[0].rate if len(lines) == 1 else None
        invoice.tax_inclusive = self.inclusive


def _read_tax_line(line: str, match: re.Match[str], amount: Decimal, style: NumberStyle) -> TaxLine:
    rate = _PERCENT.search(line)
    marked = line if style.mark_groups else mark_plain_groups(line)
    base = _TAX_BASE.search(marked)
    return TaxLine(
        label=" ".join(match["label"].split()),
        amount=amount,
        rate=parse_amount(rate.group(1)) if rate else None,
        taxable_amount=parse_amount(base["base"], style) if base else None,
    )


def find_totals(lines: list[str], invoice: Invoice, style: NumberStyle) -> None:
    """Fill the totals fields of ``invoice`` from ``lines``.

    Problems (an amount that cannot be read, or can be read in two ways) are
    added to ``invoice.warnings``.
    """
    totals: dict[int, Decimal] = {}
    converted: dict[int, Decimal] = {}  # totals in another currency, used if there is no other
    before_tax: Decimal | None = None
    taxes = _TaxLines()
    taxes_closed = False  # a total after the tax lines ends them

    for raw_line in lines:
        line = flatten_pipes(raw_line)
        if not is_totals_line(line) or _OTHER_TOTAL.match(line):
            continue
        token = _last_amount(line, style, invoice.currency)
        if token is None:
            continue
        shown = token.replace(GROUP_MARK, " ")
        shown = shown if len(shown) <= 40 else shown[:37] + "..."
        amount = parse_amount(token, style)
        if amount is None:
            invoice.warnings.append(f"could not read the amount {shown!r} in {' '.join(line.split())[:60]!r}")
            continue

        name = None
        if _SUBTOTAL.match(line):
            if invoice.subtotal is None:
                name, invoice.subtotal = "subtotal", amount
        elif _TAX_TOTAL.match(line):
            if taxes.stated_total is None and not taxes_closed:
                name, taxes.stated_total = "total tax", amount
        elif tax := _TAX.match(line):
            if not taxes_closed:
                name = "tax"
                inclusive = bool(tax["incl"]) or _INCLUDED_AFTER.match(line[tax.end() :]) is not None
                taxes.add(_read_tax_line(line, tax, amount, style), inclusive)
        elif _SHIPPING.match(line):
            if invoice.shipping is None:
                name, invoice.shipping = "shipping", amount
        elif _DISCOUNT.match(line):
            if invoice.discount is None:
                name, invoice.discount = "discount", abs(amount)
        elif _ROUNDING.match(line):
            if invoice.rounding is None:
                # The sign may stand in brackets or in a word, away from the number.
                signed = -amount if amount > 0 and _ROUNDED_DOWN.search(line) else amount
                name, invoice.rounding = "rounding", signed
        elif _TOTAL_BEFORE_TAX.match(line):
            if before_tax is None:
                name, before_tax = "total before tax", amount
        else:
            rank = next(i for i, pattern in enumerate(_TOTAL_LABELS) if pattern.match(line))
            if names_other_currency(token, invoice.currency):
                converted.setdefault(rank, amount)
                continue
            has_tax = bool(taxes.lines) or taxes.stated_total is not None
            if rank == _PLAIN_TOTAL in totals and has_tax and not taxes_closed:
                # "Total", tax lines, "Total" again: the first one was before tax.
                before_tax = totals.pop(rank) if before_tax is None else before_tax
            if rank not in totals:
                name, totals[rank] = "total", amount
            taxes_closed = taxes_closed or has_tax
        if name is not None and (reading := ambiguity(token, style)):
            invoice.warnings.append(f"{name} {reading}")

    if invoice.subtotal is None:
        invoice.subtotal = before_tax
    taxes.store(invoice)
    if found := totals or converted:
        invoice.total = found[min(found)]
