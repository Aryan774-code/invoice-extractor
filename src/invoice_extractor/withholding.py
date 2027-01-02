"""Withholding tax (such as TDS) and reverse-charge notes.

A withholding line says that the customer keeps part of the payment back and
pays it to the tax office: "Less: TDS @ 10%  100.00", "Withholding tax (15%)
-150.00", "Backup withholding". It is not a tax that the invoice charges, so it
is kept apart from ``Invoice.tax``: the amount goes to ``Invoice.withholding``
and what is left to pay to ``Invoice.amount_payable``.

A reverse-charge note says that the customer accounts for the VAT or GST. It
sets ``Invoice.reverse_charge``; a tax amount that such an invoice shows for
information is then not expected to be part of the total.

:func:`read_withholding` runs before the totals block is read, and
:func:`other_totals` and :func:`check_withholding` are used by the validation.
"""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from invoice_extractor import totals as _totals
from invoice_extractor.amounts import GROUP_MARK, NumberStyle, ambiguity, mark_plain_groups, parse_amount
from invoice_extractor.dates import strip_dates
from invoice_extractor.models import Invoice

#: The keys ``Invoice.to_dict`` adds when a document has a withholding line or a reverse-charge note.
WITHHOLDING_KEYS = (
    "withholding",
    "withholding_rate_percent",
    "withholding_label",
    "withholding_base",
    "amount_payable",
    "reverse_charge",
)

_KIND = r"(?:income|federal|state|sales|service|advance|corporate)\s+"
_NAME = r"(?:tax|vat|gst)"
_TDS = r"t\.?d\.?s\b\.?+"
#: Words after the label that make the line something else: a number, a certificate, a rule.
_NOT_AN_AMOUNT = (
    r"(?!\s*#)(?!\s*(?:id|no\.?|number|num|reg\w*|ref\w*|code|certificates?|cert|account|agent|statement"
    r"|exempt\w*|rules?|polic\w+|forms?)\b)"
)
_LINE = re.compile(
    r"^\s*(?:(?:less|deduct|minus)\b\s*:?\s*|\(\s*-\s*\)\s*|-\s+)?"
    rf"(?P<label>{_TDS}"
    rf"|tax\s+deducted\s+at\s+source(?:\s*\(\s*t\.?d\.?s\.?\s*\))?+"
    rf"|(?:{_KIND})?{_NAME}\s+(?:withheld|withholding)\b"
    rf"|(?:backup\s+)?withholding\b(?:\s+(?:{_KIND})?{_NAME}\b)?+"
    rf"|w\.?h\.?t\b\.?+){_NOT_AN_AMOUNT}",
    re.IGNORECASE,
)
#: Between the label and its amount there is a column gap, a colon or an equals sign ...
_GAP = re.compile(r"(?:\s{2,}|\t|[:=]\s*)$")
_WORD = re.compile(r"[A-Za-z]{2,}")
#: ... or only a few words ("u/s 194J", "on 55,000.00"); a sentence is not a totals line.
_WORDS_WITH_GAP, _WORDS_WITHOUT = 6, 3
#: "u/s 194", "under sections 194, 195", "Act 1961": the number of a law, not an amount.
_LAW_REFERENCE = re.compile(
    r"(?:\bu\s?/\s?s\b\.?|\b(?:under|sections?|secs?|articles?|rules?|act)\b\.?|\u00a7)[\s:,]*"
    r"(?:\d+[A-Za-z]{0,3}\s*(?:[,/&]|and\b)\s*)*$",
    re.IGNORECASE,
)
#: How far before a number it is looked for, so that a line full of numbers stays cheap.
_LAW_REFERENCE_LENGTH = 60
#: What tells two withholding lines with the same name and amount apart: the
#: tax it is for (half CGST, half SGST) or the section of the law.
_PART = re.compile(r"\b(?:(?:[csi]|ut)gst|cess|surcharge|19\d[A-Z]{0,2})\b", re.IGNORECASE)

#: In an item table without quantities: "TDS return filing  500.00" is a
#: service, "TDS on professional fees  500.00" is not. A line that is marked as
#: a deduction, or whose first telling word belongs to a withholding, is none.
_DEDUCTED = re.compile(r"^\s*(?:less|deduct|minus)\b|^\s*(?:\(\s*-\s*\)|-)|%", re.IGNORECASE)
_BRACKETS = re.compile(r"\([^()]*\)")
_WHOLE_WORD = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]{2,}(?![A-Za-z0-9])")
_OTHER_TAXES = frozenset("tax taxes vat gst cgst sgst igst utgst tcs tds and".split())
_WITHHOLDING_WORDS = frozenset(
    "on of at as by for from in to under per section sections sec act rule amount amt value rate base basis"
    " deducted deductible deduction withheld applicable payable receivable recoverable".split()
)
_AFTER_AMOUNT = re.compile(r"^[\s).,;*/-]*(?:only\b)?[\s.]*$", re.IGNORECASE)

#: What is left to pay once the withholding is taken off. "Balance due" is left
#: out on purpose: it is what remains after payments, which are not read.
_PAYABLE = re.compile(
    r"^\s*(?:net\s+(?:amount\s+)?(?:payable|receivable|due|to\s+pay|to\s+be\s+paid)"
    r"|(?:total\s+)?amount\s+(?:payable|receivable|due|to\s+pay|to\s+be\s+paid)"
    r"|total\s+(?:payable|receivable|due)"
    r"|payable\s+amount"
    r"|(?:net|total|amount)\b[^\d\n]{0,30}?\bafter\s+(?:t\.?d\.?s|withholding|wht|deduction))\b",
    re.IGNORECASE,
)

_REVERSE_CHARGE = re.compile(
    r"\breverse[\s-]?charged?\b|(?-i:\bRCM\b)"
    r"|\b(?:vat|gst|tax)\b[^.\n]{0,40}?\b(?:accounted\s+for|payable|paid)\s+by\s+(?:the\s+)?(?:service\s+)?"
    r"(?:recipient|customer|buyer|purchaser)\b"
    r"|\b(?:recipient|customer|buyer|purchaser)\b[^.\n]{0,20}?\b(?:liable|to\s+account)\s+for\s+(?:the\s+)?"
    r"(?:vat|gst|tax)\b",
    re.IGNORECASE,
)
_YES_NO_CHOICE = re.compile(r"\(?\s*\by(?:es)?\s*/\s*no?\b\s*\)?", re.IGNORECASE)
_FIELD_START = (
    r"^[\s:=?\-\u2013]*(?:(?:mechanism|basis)\b\s*)?(?:\(\s*rcm\s*\)\s*)?(?:applicable\s*)?[\s:=?\-\u2013]*"
)
#: An answer ends the line, or a column gap, punctuation or the label of another
#: field follows: "No      Place of Supply : Delhi". In "No VAT charged" it is no answer.
_ANSWER_END = (
    r"(?:\W*$|\s{2,}|\t|[.,;)\]](?=\s)|\s[-\u2013]\s"
    r"|\s(?!(?:vat|gst|tax)\b)(?-i:[A-Z])[^\W\d][\w.\-]*(?:\s[\w.\-]+){0,3}\s?:)"
)
_ANSWER_NO = re.compile(
    _FIELD_START + rf"(?:(?:no|n|nil|none|n\s*/\s*a|false){_ANSWER_END}"
    r"|not\b|does\s+not\b|is\s+not\b|doesn't\b|isn't\b)",
    re.IGNORECASE,
)
_ANSWER_YES = re.compile(_FIELD_START + rf"(?:yes|y|true){_ANSWER_END}", re.IGNORECASE)
#: "GST Payable on Reverse Charge   0.00": the line of an Indian invoice for the amount of that tax. Nothing
#: is payable, so it does not apply. "VAT reverse charge   0.00" is a zero VAT because it applies.
_TAX_ON_IT = re.compile(
    r"(?:\bgst\b[^.;]{0,30}\b(?:on|under)|\btax\b[^.;]{0,30}\b(?:payable\s+(?:on|under)|subject\s+to))\s+(?:the\s+)?$",
    re.IGNORECASE,
)
_ANSWER_ZERO = re.compile(
    r"^[\s:=]*(?:(?:mechanism|basis)\b\s*)?(?:\(\s*(?:rcm|[a-z]{3}|rs\.?|\u20b9)\s*\)\s*)?[\s:=]*"
    r"(?:(?:(?:rs\.?|inr|\u20b9)\s*)?0+(?:[.,]0+)?(?:\s*/-)?(?:\s*(?:inr|\u20b9))?|[:\s][-\u2013\u2014])(?:\s*$|\s{2,}|\t)",
    re.IGNORECASE,
)
_DENIED_BEFORE = re.compile(r"\b(?:no|not|non|without|exempt\s+from|outside)\b[^.;]{0,30}$", re.IGNORECASE)

_ONE = Decimal(1)
_PERCENT = Decimal("0.01")


def _prepare(line: str, style: NumberStyle) -> str:
    """Return ``line`` as the totals block reads it: no pipes, percentages or dates."""
    line = strip_dates(_totals._PERCENT.sub(" ", _totals.flatten_pipes(line)))
    line = _totals._DETACHED_MINUS.sub("-", line)
    return line if style.mark_groups else mark_plain_groups(line)


def _parts(line: str, style: NumberStyle) -> tuple[re.Match[str], re.Match[str], str] | None:
    """Return the label, the amount token and the prepared text of a withholding line."""
    prepared = _prepare(line, style)
    label = _LINE.match(prepared)
    if label is None:
        return None
    tokens = [
        match
        for match in _totals._MONEY.finditer(prepared, label.end())
        if _totals._HAS_CENTS.search(match.group(0))
        or not _LAW_REFERENCE.search(prepared, max(label.end(), match.start() - _LAW_REFERENCE_LENGTH), match.start())
    ]
    with_cents = [match for match in tokens if _totals._HAS_CENTS.search(match.group(0))]
    if not tokens:
        return None
    token = (with_cents or tokens)[-1]
    between = prepared[label.end() : token.start()]
    allowed = _WORDS_WITH_GAP if _GAP.search(between) else _WORDS_WITHOUT
    if len(_WORD.findall(between)) > allowed or not _AFTER_AMOUNT.match(prepared[token.end() :]):
        return None
    return label, token, prepared


def is_withholding_line(line: str) -> bool:
    """Whether ``line`` states an amount of tax withheld, such as "Less: TDS @ 10%  100.00"."""
    return _parts(line, NumberStyle()) is not None


def names_an_item(line: str) -> bool:
    """Whether a withholding line may as well be an item, such as "TDS return filing  500.00".

    Only for a row of an item table that has no quantities or unit prices;
    anywhere else such a line is taken for a withholding.
    """
    parts = _parts(line, NumberStyle())
    if parts is None or _DEDUCTED.search(line):
        return False
    label, token, prepared = parts
    if "-" in token.group(0) or "(" in token.group(0):
        return False
    between = _BRACKETS.sub(" ", prepared[label.end() : token.start()])
    words = (word.lower() for word in _WHOLE_WORD.findall(between))
    telling = next((word for word in words if word not in _OTHER_TAXES), None)
    return telling is not None and telling not in _WITHHOLDING_WORDS


class _Lines:
    """The withholding lines of one document; a line repeated in a summary counts once.

    Two lines with the same name and amount are both counted if each says what
    it is for and that differs: "TDS CGST  10.00" and "TDS SGST  10.00".
    """

    def __init__(self) -> None:
        self.found: list[tuple[str, Decimal, Decimal | None, Decimal | None]] = []
        self._parts: list[frozenset[str]] = []

    def add(
        self, label: str, amount: Decimal, rate: Decimal | None, base: Decimal | None, part: frozenset[str]
    ) -> None:
        for known, known_part in zip(self.found, self._parts, strict=True):
            same = (known[0].lower(), known[1]) == (label.lower(), amount)
            if same and (part <= known_part or known_part <= part):
                return
        self.found.append((label, amount, rate, base))
        self._parts.append(part)

    def store(self, invoice: Invoice) -> None:
        if not self.found:
            return
        labels = list(dict.fromkeys(label for label, _, _, _ in self.found))
        invoice.withholding = sum((amount for _, amount, _, _ in self.found), Decimal(0))
        invoice.withholding_label = " + ".join(labels)
        if len(self.found) == 1:
            invoice.withholding_rate, invoice.withholding_base = self.found[0][2], self.found[0][3]


def _read_line(line: str, style: NumberStyle, lines: _Lines, warnings: list[str]) -> bool:
    """Add ``line`` to ``lines`` if it is a withholding line; say whether it was one."""
    parts = _parts(line, style)
    if parts is None:
        return False
    label, token, prepared = parts
    amount = parse_amount(token.group(0), style)
    if amount is None:
        shown = token.group(0).replace(GROUP_MARK, " ")
        shown = shown if len(shown) <= 40 else shown[:37] + "..."
        text = " ".join(_totals.flatten_pipes(line).replace(GROUP_MARK, " ").split())[:60]
        warnings.append(f"could not read the amount {shown!r} in {text!r}")
        return True
    rate = _totals._PERCENT.search(line)
    base = _totals._TAX_BASE.search(prepared, label.end())
    stated_base = None
    if base is not None and base.start("base") != token.start():
        stated_base = parse_amount(base["base"], style)
    lines.add(
        " ".join(label["label"].split()),
        abs(amount),
        parse_amount(rate.group(1)) if rate else None,
        abs(stated_base) if stated_base is not None else None,
        frozenset(part.lower() for part in _PART.findall(prepared, label.end(), token.start())),
    )
    if reading := ambiguity(token.group(0), style):
        warnings.append(f"withholding {reading}")
    return True


def _total_on(line: str, style: NumberStyle, currency: str | None) -> tuple[int, Decimal] | None:
    """Return the rank and amount of ``line`` if the totals block will read it as a total."""
    flat = _totals.flatten_pipes(line)
    if not _totals.is_totals_line(flat) or _totals._OTHER_TOTAL.match(flat):
        return None
    other = (
        _totals._SUBTOTAL, _totals._TAX_TOTAL, _totals._TAX, _totals._SHIPPING,
        _totals._DISCOUNT, _totals._ROUNDING, _totals._TOTAL_BEFORE_TAX,
    )  # fmt: skip
    if any(pattern.match(flat) for pattern in other):
        return None
    amount = _amount_on(flat, style, currency)
    rank = next((index for index, pattern in enumerate(_totals._TOTAL_LABELS) if pattern.match(flat)), None)
    return None if amount is None or rank is None else (rank, amount)


def _amount_on(flat: str, style: NumberStyle, currency: str | None) -> Decimal | None:
    token = _totals._last_amount(flat, style, currency)
    return None if token is None else parse_amount(token, style)


def _reverse_charge(lines: list[str]) -> bool | None:
    """Return what the document says about reverse charge: applies, does not, or nothing.

    "Reverse charge: No" and "Reverse charge: Yes" are answers and win over a
    mere mention; a mention without an answer means that it applies. Tax payable
    "on reverse charge" of 0.00 means that it does not, if nothing else is said.
    """
    mentioned = False
    zero = False
    answers: list[bool] = []
    for raw_line in lines:
        line = _totals.flatten_pipes(raw_line.replace(GROUP_MARK, " "))
        for match in _REVERSE_CHARGE.finditer(line):
            if re.search(r"charge\s*\(\s*$", line[: match.start()], re.IGNORECASE):
                continue  # "Reverse Charge (RCM)" is one mention
            after = _YES_NO_CHOICE.sub(" ", line[match.end() :])
            if _ANSWER_NO.match(after) or _DENIED_BEFORE.search(line[: match.start()]):
                answers.append(False)
            elif _ANSWER_YES.match(after):
                answers.append(True)
            elif _ANSWER_ZERO.match(after) and _TAX_ON_IT.search(line[: match.start()]):
                zero = True
            else:
                mentioned = True
    if answers:
        return answers[0]
    if mentioned:
        return True
    return False if zero else None


def read_withholding(lines: list[str], rest: list[str], invoice: Invoice, style: NumberStyle) -> list[str]:
    """Fill the withholding and reverse-charge fields of ``invoice``.

    ``lines`` is the whole document and ``rest`` the lines outside the item
    table. Returns ``rest`` without the lines that were read here, for the
    totals block: a withholding line is not a tax, and "Net amount receivable"
    below one is not a subtotal.
    """
    invoice.reverse_charge = _reverse_charge(lines)
    found = _Lines()
    is_withholding = [_read_line(line, style, found, invoice.warnings) for line in rest]
    found.store(invoice)
    if True not in is_withholding:
        return rest

    first = is_withholding.index(True)
    total_before = any(_total_on(line, style, invoice.currency) is not None for line in rest[:first])
    kept = rest[:first]
    totals_after: dict[int, Decimal] = {}
    stated: Decimal | None = None
    for line, withholding in zip(rest[first:], is_withholding[first:], strict=True):
        if withholding:
            continue
        flat = _totals.flatten_pipes(line)
        if total := _total_on(line, style, invoice.currency):
            totals_after.setdefault(*total)
        if _PAYABLE.match(flat) and (amount := _amount_on(flat, style, invoice.currency)) is not None:
            stated = amount if stated is None else stated
            if _totals._SUBTOTAL.match(flat):
                continue  # "Net amount payable" would be read as the subtotal
        kept.append(line)
    if invoice.withholding is not None:
        # Withheld above the total: the total is what is left to pay, and the
        # totals block will pick the same line as here.
        net_total = totals_after[min(totals_after)] if totals_after and not total_before else None
        invoice.amount_payable = net_total if net_total is not None else stated
    return kept


# --- validation -----------------------------------------------------------------------


def _fmt(value: Decimal, unit: Decimal) -> str:
    try:
        return str(value.quantize(unit, rounding=ROUND_HALF_UP))
    except InvalidOperation:  # more digits than the decimal context holds
        return str(value)


def _signed(invoice: Invoice, before_tax: Decimal | None) -> Decimal | None:
    """Return the withholding as it reduces the total: on a credit note it makes the credit smaller."""
    if invoice.withholding is None:
        return None
    reference = before_tax if before_tax is not None else invoice.total
    return -invoice.withholding if reference is not None and reference < 0 else invoice.withholding


def other_totals(invoice: Invoice, accepted: list[Decimal], before_tax: Decimal) -> list[Decimal]:
    """Return the totals that are right besides ``accepted``.

    Under reverse charge the tax is not part of the total, and a total below a
    withholding line is less that amount.
    """
    more = [before_tax] if invoice.reverse_charge else []
    withheld = _signed(invoice, before_tax)
    if withheld is not None:
        more += [candidate - withheld for candidate in (*accepted, *more)]
    return more


def check_withholding(invoice: Invoice, before_tax: Decimal | None, unit: Decimal) -> list[str]:
    """Check the withholding against its rate, and the amount payable against the total.

    ``before_tax`` is the subtotal less discount plus shipping and rounding, or
    ``None`` when the document has neither a subtotal nor item rows. A
    withholding is often rounded to a whole unit of the currency, so it may be
    off by that much from its rate.
    """
    warnings: list[str] = []
    total, tax = invoice.total, invoice.tax or Decimal(0)
    withheld = _signed(invoice, before_tax)
    gross = [] if before_tax is None else [before_tax + tax]
    if before_tax is not None and (invoice.tax_inclusive or invoice.reverse_charge):
        gross.append(before_tax)

    if invoice.reverse_charge and before_tax is not None and total is not None and abs(tax) > unit:
        less = (Decimal(0), withheld or Decimal(0))
        without_tax = any(abs(before_tax - part - total) <= unit for part in less)
        with_tax = any(abs(before_tax + tax - part - total) <= unit for part in less)
        if with_tax and not without_tax and not invoice.tax_inclusive:
            warnings.append(f"reverse charge is noted, but tax {_fmt(tax, unit)} is added to the total")

    if invoice.withholding is None or withheld is None:
        return warnings
    shown = _fmt(invoice.withholding, unit)

    rate = invoice.withholding_rate
    bases = [invoice.withholding_base] if invoice.withholding_base is not None else []
    if not bases and before_tax is not None:
        # What the rate applies to varies: the amount before tax, with tax, or the bare subtotal.
        bases = [before_tax, before_tax + tax, *([invoice.subtotal] if invoice.subtotal is not None else [])]
    if rate is not None and bases:
        slack = max(2 * unit, _ONE)
        if all(abs(abs(base) * rate * _PERCENT - invoice.withholding) > slack for base in bases):
            expected = abs(bases[0]) * rate * _PERCENT
            warnings.append(
                f"withholding {shown} does not match {rate}% of {_fmt(abs(bases[0]), unit)} ({_fmt(expected, unit)})"
            )

    payable = invoice.amount_payable
    if total is None:
        return warnings
    less_withholding = (
        f"amount payable {{}} does not match the total {_fmt(total, unit)} less withholding {shown} "
        f"({_fmt(total - withheld, unit)})"
    )
    if not gross:
        # Nothing says whether the total is before or after the withholding.
        if payable is not None and all(abs(payable - candidate) > unit for candidate in (total - withheld, total)):
            warnings.append(less_withholding.format(_fmt(payable, unit)))
        return warnings

    is_gross = any(abs(candidate - total) <= unit for candidate in gross)
    is_net = any(abs(candidate - withheld - total) <= unit for candidate in gross)
    if not is_gross and not is_net:
        warnings.append(
            f"the total {_fmt(total, unit)} is neither {_fmt(gross[0], unit)} nor that less withholding {shown} "
            f"({_fmt(gross[0] - withheld, unit)})"
        )
    elif payable is not None and is_gross and not is_net and abs(payable - (total - withheld)) > unit:
        warnings.append(less_withholding.format(_fmt(payable, unit)))
    elif payable is not None and is_net and not is_gross and abs(payable - total) > unit:
        warnings.append(
            f"amount payable {_fmt(payable, unit)} does not match the total {_fmt(total, unit)}, "
            f"which is already less withholding {shown}"
        )
    return warnings
