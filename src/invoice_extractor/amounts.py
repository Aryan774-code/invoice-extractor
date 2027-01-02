"""Parsing of money amounts and currency detection."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

CURRENCY_SYMBOLS = {
    "$": "USD", "\u20ac": "EUR", "\u00a3": "GBP", "\u20b9": "INR", "\u00a5": "JPY",
    "\u20ba": "TRY", "\u20a9": "KRW", "\u20aa": "ILS", "\u20bd": "RUB", "\u20ab": "VND",
    "\u20b1": "PHP", "\u0e3f": "THB",
}  # fmt: skip
CURRENCY_CODES = (
    "USD", "EUR", "GBP", "INR", "CAD", "AUD", "CHF", "JPY", "SGD", "AED", "NZD", "SEK",
    "NOK", "DKK", "PLN", "CZK", "HUF", "RON", "CNY", "HKD", "KRW", "ILS", "SAR", "QAR",
    "ZAR", "BRL", "MXN", "THB", "MYR", "IDR", "PKR", "LKR", "NPR", "BDT", "VND", "RUB",
)  # fmt: skip
#: Codes that are also everyday words in capitals ("TRY", "PHP"): accepted next
#: to an amount or on a ``Currency:`` line, never from free text.
_WORDLIKE_CODES = ("TRY", "PHP")

#: Currencies whose smallest unit is not a hundredth: ISO 4217 minor-unit digits.
_MINOR_UNIT_DIGITS = {"JPY": 0, "KRW": 0, "VND": 0}
#: An amount with more digits than this before the decimal point is not money.
MAX_AMOUNT_DIGITS = 15
#: Longer runs of digits are not parsed at all; they would only slow arithmetic down.
_MAX_DIGITS = 64


def minor_unit(currency: str | None) -> Decimal:
    """Return the smallest unit of ``currency``: 0.01 for most, 1 for JPY, KRW and VND."""
    return Decimal(1).scaleb(-_MINOR_UNIT_DIGITS.get(currency or "", 2))

#: Dollar signs that name their country. A bare ``$`` is assumed to be USD.
_DOLLARS = {
    "US$": "USD", "CA$": "CAD", "C$": "CAD", "AU$": "AUD", "A$": "AUD", "NZ$": "NZD",
    "S$": "SGD", "HK$": "HKD", "R$": "BRL", "MX$": "MXN", "CDN$": "CAD", "CDN $": "CAD",
    "CAN$": "CAD", "CAN $": "CAD",
}  # fmt: skip
#: Codes a symbol can stand for, besides its default in ``CURRENCY_SYMBOLS``.
_SHARED_SYMBOLS = {
    "USD": {"CAD", "AUD", "SGD", "NZD", "HKD", "MXN"},
    "JPY": {"CNY"},
    "INR": {"PKR", "LKR", "NPR"},
}

#: Stands in for a space that groups thousands inside one number, so that the
#: remaining whitespace of a line can be treated as column separators.
GROUP_MARK = "\ue000"
#: A line holding only this stands for a page break (a form feed in the input).
PAGE_MARK = "\ue001"
_FIXED_SPACES = "\u00a0\u202f\u2007\u2009"
_APOSTROPHES = "'\u2019"

SYMBOL_CLASS = "[" + re.escape("".join(CURRENCY_SYMBOLS)) + "]"
_CODE_GROUP = "(?:" + "|".join(CURRENCY_CODES + _WORDLIKE_CODES) + ")"
_DOLLAR_GROUP = "(?:" + "|".join(re.escape(d) for d in sorted(_DOLLARS, key=len, reverse=True)) + ")"
#: The names of currencies, for a sentence or line that states one: "All prices in Australian dollars".
_CURRENCY_NAMES = {
    "USD": r"(?:US|U\.S\.|USA|American|United States) dollars?", "CAD": r"Canadian dollars?|CDN", "AUD": r"Australian dollars?",
    "NZD": r"New Zealand dollars?", "SGD": r"Singapore(?:an)? dollars?", "HKD": r"Hong Kong dollars?", "EUR": r"euros?",
    "GBP": r"(?:British )?pounds? sterling|British pounds?|sterling", "CHF": r"Swiss francs?", "INR": r"Indian rupees?",
}  # fmt: skip
_NAME_GROUP = "(?:" + "|".join(_CURRENCY_NAMES.values()) + ")"
_BEFORE = rf"(?:\b{_CODE_GROUP}(?:\s?{SYMBOL_CLASS})?|\b{_DOLLAR_GROUP}|{SYMBOL_CLASS}|\bRs\.?)\s?"
_AFTER = rf"(?:\s?(?:{_CODE_GROUP}\b|{SYMBOL_CLASS}(?!\d)))"

#: Regex source for the digits of one number, grouping and decimals included.
DIGITS_PATTERN = rf"(?:\d{{1,3}}(?:[{GROUP_MARK}{_APOSTROPHES}]\d{{3}})+(?!\d)(?:[.,]\d+)?|\d[\d.,]*)"

#: Regex source for one money token such as ``$1,234.50``, ``-£250.00``,
#: ``1.234,50 EUR``, ``(75.00)`` or ``75.00-``. Parentheses need decimals or a
#: symbol, so that "Model X (2026)" is not read as an amount.
MONEY_PATTERN = (
    rf"(?:-?(?:{_BEFORE})?-?{DIGITS_PATTERN}(?:/-|-(?!\w))?{_AFTER}?"
    rf"|(?:{_BEFORE})?\((?=[^)]*(?:[.,]\d\d|{SYMBOL_CLASS}))\s?(?:{_BEFORE})?{DIGITS_PATTERN}\s?\){_AFTER}?)"
)

#: "Currency: EUR", "Invoice currency is EUR", "Currency code: EUR".
_STATED_CURRENCY = re.compile(
    rf"\bcurrency(?:[ \t]+code)?(?:[ \t]+is)?\s*[:\-]?\s*({_CODE_GROUP}\b|{_DOLLAR_GROUP}|{_NAME_GROUP}\b)", re.IGNORECASE
)
#: Before "currency" in its column: "Account currency: EUR" says nothing about the amounts of the invoice.
_OTHER_CURRENCY = re.compile(
    r"\b(?:accounts?|bank|card|foreign|local|home|base|reporting|other|alternative|secondary|original"
    r"|accept\w*|equivalent|conver\w+|exchange)\b[^\n]*$",
    re.IGNORECASE,
)
#: Words that an ISO code may follow to name the currency of the amounts:
#: "Amount (CAD)", "Total in EUR", "All prices are in CHF".
_MONEY_WORD = (
    r"(?:amounts?|totals?|sub-?totals?|prices?|values?|rates?|costs?|charges?|fees?|figures"
    r"|due|payable|balance|tax|vat|gst|invoiced|billed|quoted|stated|shown)"
)
_CODE_BY_AMOUNT = re.compile(
    # "CAD 50.00", "CAD $50.00", "CAD -$50.00"
    rf"\b({_CODE_GROUP})[ \t]?-?(?:{SYMBOL_CLASS}[ \t]?)?-?(?=\d)|(?:(?<=\d)|(?<=\d[)\-]))[ \t]?({_CODE_GROUP})\b"
    # "$50.00 (CAD)", "50.00 [EUR]". In "Drawing 5 (CAD)" no amount stands before the bracket.
    rf"|(?:{SYMBOL_CLASS}[ \t]?-?\d[\d.,]*|[.,]\d\d)\)?[ \t]{{0,2}}[(\[](?:in[ \t]+)?({_CODE_GROUP})[)\]]"
    rf"|(?i:\b{_MONEY_WORD})[ \t]*[(\[](?:{SYMBOL_CLASS}\s?)?({_CODE_GROUP})(?:\s?{SYMBOL_CLASS})?[)\]]"
    # "Total NOK     51 000,63": the code between a money word and its amount.
    rf"|(?i:\b{_MONEY_WORD})[ \t]+({_CODE_GROUP})(?=[ \t]*:?[ \t]*[-(]?\d)"
    # "Total credit EUR   2.152,12", "Amount to pay NOK   21 771,25": the same with a
    # label of up to three words, which must then begin the line.
    rf"|(?im:^[ \t]*{_MONEY_WORD})(?:[ \t][a-z]+){{1,2}}[ \t]+({_CODE_GROUP})(?=[ \t]*:?[ \t]*[-(]?\d)"
)
#: The same before a symbol, where the label begins its column: "Total CAD: $50.00", "Total SGD    -$50.00".
#: "Drawing fee CAD    $50.00" can be an item.
_CODE_THEN_SYMBOL = re.compile(
    rf"(?im:(?:^|\t|\||[ ]{{2}})[ ]*{_MONEY_WORD}(?:[ \t][a-z]+){{0,2}}?)[ \t]+({_CODE_GROUP})"
    rf"[ \t]*:?[ \t]*[-(]?{SYMBOL_CLASS}[ \t]?-?\d"
)
#: "CDN" is Canadian dollars only next to a "$" or after the label of an amount; "5 CDN nodes" are goods.
_CANADIAN = re.compile(
    r"\$[ \t]?-?\d[\d.,]*\)?\s{0,2}\(?CDN\b"
    rf"|(?im:(?:^|\t|\||[ ]{{2}})[ ]*{_MONEY_WORD}(?:[ \t][a-z]+){{0,2}}?)[ \t]+\(?CDN\)?[ \t]*:?[ \t]*[-(]?"
    r"(?:\$[ \t]?-?\d|\d[\d,]*\.\d\d\b)"
)
#: A number that counts goods, and a code that begins their name: "2 CAD drawings", "CAD 3D modelling",
#: "USD 50 gift card". In "a fee of 15 USD is charged" and "50 EUR per month" it is an amount.
_NAME_FOLLOWS = (
    r"[ \t]+(?!(?:per|each|is|are|was|were|will|be|by|for|on|in|at|to|and|or|if|via|from|with|of|as|plus|incl\w*|excl\w*"
    r"|net|gross|payable|due|paid|only)\b)[A-Za-z]"
)
_GOODS = re.compile(
    rf"(?<![\d.,$\-])(\d{{1,4}}[ \t]+){_CODE_GROUP}(?={_NAME_FOLLOWS})"
    rf"|\b{_CODE_GROUP}([ \t]?\d{{1,4}}(?:[A-Za-z]|(?={_NAME_FOLLOWS})))"
)
#: A currency named in words: "All amounts in CAD", "Prices in Australian dollars". "Fees for payments in EUR" and
#: "Prices in EUR on request" are about other amounts.
_CODE_IN_WORDS = re.compile(
    rf"(?i:\b{_MONEY_WORD}\b(?![^.\n\d]{{0,24}}?\bfor[ \t](?:\w+[ \t])?(?:payment|transfer|cheque|check)s?[ \t]+in\b)"
    r"[^.\n\d]{0,24}?\bin[ \t]+(?:the[ \t]+)?)"
    rf"((?:{'|'.join(CURRENCY_CODES)})\b|{_DOLLAR_GROUP}(?!\d)|(?i:{_NAME_GROUP})\b)"
    r"(?![^.\n]*(?i:\b(?:on[ \t]+request|available)\b))"
)
#: A code alone in a cell ("Amount    EUR"). A code inside ordinary text ("CAD drafting", "RON SMITH")
#: says nothing about the currency.
_CODE_ALONE = re.compile(
    rf"(?:^|\t|\||[ ]{{2}})[ ]*({'|'.join(CURRENCY_CODES)})[ ]*(?=$|\t|\||[ ]{{2}})", re.MULTILINE
)
#: The labels of the invoice total, the best one first. ``totals.py`` reads the total from the same list.
TOTAL_LABELS = (
    r"(?:grand total|invoice total|total amount)\b",
    r"total(?! due)\b",
    r"total due\b",
    r"(?:amount (?:due|payable|to pay|to be paid)|net payable)\b",
    r"balance due\b",
)
#: The label of a total or subtotal, where the currency of the document stands.
_TOTAL_LABEL = rf"(?:sub[ -]?total\b|{'|'.join(TOTAL_LABELS)})"
#: It begins the line or a column of it, as the totals can stand to the right of something else.
_TOTAL_CELL = re.compile(rf"(?:^|\t|\||[ ]{{2}})[ ]*(?={_TOTAL_LABEL}[^\n]*\d)", re.IGNORECASE)
#: Other lines of the totals, which can come after the last total.
_TOTALS_ROW = re.compile(
    r"[ \t|]*(?:add|net|grand|amount|balance|payable|due|discount|shipping|freight|round\w*|tax|vat|sales tax|[a-z]?[gphq]st)\b",
    re.IGNORECASE,
)
_TABLE_HEADER = re.compile(
    r"^(?=.*\b(?:description|item|service|product|details|particulars)s?\b)(?=.*\b(?:amount|total|price|value)\b)[^\d:]*$",
    re.IGNORECASE,
)
#: The name of a money column with its currency: "Amount AUD", "AUD Amount", "Price (EUR)", "Total A$".
_COLUMN_WORD = r"(?:amounts?|total|prices?|values?|rate|cost|charge|fee|net|gross|extended)"
_COLUMN_MARK = rf"{_CODE_GROUP}|{_DOLLAR_GROUP}|{SYMBOL_CLASS}"
_COLUMN_CURRENCY = re.compile(
    rf"(?i:\b{_COLUMN_WORD})(?:[ \t]+in)?[ \t]*[(\[]?[ \t]*({_COLUMN_MARK})(?![A-Za-z])"
    rf"|(?<![A-Za-z$])({_COLUMN_MARK})[)\]]?[ \t]*(?i:{_COLUMN_WORD}\b)"
    rf"|(?:^|\t|\||[ ]{{2}})[ ]*({_COLUMN_MARK})[ ]*(?=$|\t|\||[ ]{{2}})"
)
#: "Equivalent to CAD 1,350.00", "(approx. USD 735.00)", "USD 27.23 accepted": an amount
#: in another currency than that of the invoice.
_CONVERSION = re.compile(
    r"\b(?:equivalents?|equiv|equals|approx\w*|convert\w*|conversions?|exchange|fx|accept\w*|for (?:information|reference))\b|[\u2248~]",
    re.IGNORECASE,
)
_SUBTOTAL = re.compile(r"[ \t|]*sub", re.IGNORECASE)
#: Where the line of a total falls into parts: at a bracket, a comma, a slash or a wide gap.
_LINE_PARTS = re.compile(r"(?=[(\[])|(?<=[)\]])|(?<=[,;])(?=\s)|(?<=\s)(?=[/=]\s)|(?<=\s\s)(?=\S)")
#: How far before a bracket the amount that it repeats is looked for, so that a line full of them stays cheap.
_LENGTH_BEFORE = 100
#: A number that can only be an amount: with cents or a currency.
_SURE_AMOUNT = re.compile(
    rf"(?:\b{_CODE_GROUP}|\bRs\.?|{SYMBOL_CLASS})[ \t]?[-(]?\d|\d[.,]\d\d(?!\d)|\d[ \t]?(?:{SYMBOL_CLASS}|{_CODE_GROUP}\b)"
)
_DOLLAR = re.compile(rf"\b({_DOLLAR_GROUP})")
_RUPEES = re.compile(r"\bRs\.?\s?(?=-?\d)", re.IGNORECASE)
_AMOUNT = re.compile(MONEY_PATTERN)
_CELL_GAP = re.compile(r"\s{2,}|\t|\|")
#: Everything a cell with just an amount consists of besides its digits.
_AMOUNT_ONLY = re.compile(rf"(?:\b{_CODE_GROUP}(?![A-Za-z])|\b(?:{_DOLLAR_GROUP}|Rs\b)|\bCDN\b|{SYMBOL_CLASS}|[\s\d.,'()/\-])+")
_CENTS = re.compile(r"(?<![\d.,])\d[\d.,' ]*[.,]\d\d(?![\d.,]*\d)")

_GROUP_SPACE = rf"[ {_FIXED_SPACES}{GROUP_MARK}{_APOSTROPHES}]"
_NUMBER = re.compile(rf"\d{{1,3}}(?:{_GROUP_SPACE}\d{{3}})+(?!\d)(?:[.,][\d.,]*\d)?|\d[\d.,]*\d|\d")
_SPACE_GROUPED = re.compile(rf"\d{{1,3}}(?:{_GROUP_SPACE}\d{{3}})+(?:[.,]\d+)?")
_WESTERN_GROUPS = {sep: re.compile(rf"\d{{1,3}}(?:\{sep}\d{{3}})+") for sep in ",."}
_INDIAN_GROUPS = re.compile(r"\d{1,2}(?:,\d{2})+,\d{3}")

_FIXED_GROUPS = re.compile(rf"(?<![\d.,])\d{{1,3}}(?:[{_FIXED_SPACES}]\d{{3}})+(?!\d)")
_PLAIN_GROUPS = re.compile(r"(?<![\d.,])\d{1,3}(?: \d{3})+(?!\d)(?![.,]\d+[.,]\d)")


def _is_grouped(digits: str, separator: str) -> bool:
    """Whether ``separator`` splits ``digits`` into thousands (or lakhs, for commas)."""
    if _WESTERN_GROUPS[separator].fullmatch(digits):
        return True
    return separator == "," and _INDIAN_GROUPS.fullmatch(digits) is not None


def _plain_digits(digits: str, decimal_comma: bool = False) -> str | None:
    """Rewrite ``digits`` as ``1234.56``, or return ``None`` if it is malformed.

    With ``decimal_comma`` (the document writes ``2.500,00``) a point followed
    by exactly three digits groups thousands: ``3.000`` is 3000.
    """
    if re.search(_GROUP_SPACE, digits):
        if not _SPACE_GROUPED.fullmatch(digits):
            return None
        return re.sub(_GROUP_SPACE, "", digits).replace(",", ".")

    if "," in digits and "." in digits:
        decimal = "," if digits.rfind(",") > digits.rfind(".") else "."
        group = "." if decimal == "," else ","
        whole, fraction = digits.rsplit(decimal, 1)
        if not _is_grouped(whole, group):
            return None
        return f"{whole.replace(group, '')}.{fraction}"

    for separator in ",.":
        count = digits.count(separator)
        if count > 1:
            return digits.replace(separator, "") if _is_grouped(digits, separator) else None
        if count == 1:
            if separator == "," and _is_grouped(digits, ",") and not digits.startswith("0"):
                return digits.replace(",", "")
            if separator == "." and decimal_comma and _is_grouped(digits, ".") and not digits.startswith("0"):
                return digits.replace(".", "")
            return digits.replace(",", ".")
    return digits


def parse_amount(text: str, style: NumberStyle | None = None) -> Decimal | None:
    """Parse a money or quantity string into a :class:`~decimal.Decimal`.

    ``1,234.56``, ``1.234,56``, ``1 234,56`` (any kind of space, or an
    apostrophe) and the Indian ``1,23,456.00`` are understood. When only one
    kind of separator is present:

    * ``,`` followed by exactly three digits is a thousands separator
      (``1,234`` -> 1234), otherwise a decimal comma (``21,50`` -> 21.50,
      ``0,125`` -> 0.125);
    * ``.`` is a decimal point unless it appears more than once
      (``1.234.567`` -> 1234567), or ``style`` says the document uses decimal
      commas, in which case ``3.000`` is 3000.

    A leading or trailing minus sign and parentheses make the value negative.
    Returns ``None`` when ``text`` holds no number, or one whose separators do
    not form a valid number (``1,2345.00``).
    """
    cleaned = text.strip().replace("\u2212", "-")
    match = _NUMBER.search(cleaned)
    if match is None:
        return None
    before, after = cleaned[: match.start()], cleaned[match.end() :]
    negative = (
        "-" in before
        or ("(" in before and ")" in after)
        or re.match(rf"-(?:\s|\)|$|{SYMBOL_CLASS}|[A-Z])", after) is not None
    )

    digits = _plain_digits(match.group(0), decimal_comma=style is not None and style.decimal_comma)
    if digits is None or len(digits) > _MAX_DIGITS:
        return None
    try:
        value = Decimal(digits)
    except InvalidOperation:
        return None
    return -value if negative else value


@dataclass(frozen=True)
class NumberStyle:
    """How the numbers of one document are written, as far as it can be told."""

    decimal_comma: bool = False  #: some number can only be read with a decimal comma
    space_groups: bool = False  #: some number is clearly grouped with spaces
    mark_groups: bool = False  #: some number is clearly grouped with ``,`` or ``.``


_DECIMAL_COMMA = re.compile(r"(?<![\d.,])(?:\d+|\d{1,3}(?:[.\ue000 ]\d{3})+),\d{2}(?![\d.,]*\d)")
#: The last alternative is a total such as "Subtotal 3 244,56": no quantity can precede it.
_CLEAR_SPACE_GROUPS = re.compile(
    rf"\d{GROUP_MARK}\d{{3}}|(?<!\S)\d{{1,3}}(?: \d{{3}}){{2,}}[.,]\d{{2}}(?!\d)"
    rf"|(?:\s\s|{SYMBOL_CLASS}\s?)\d{{1,3}} \d{{3}}[.,]\d{{2}}(?!\d)"
    rf"|^[^\S\n]*(?:sub-?|grand )?total[^\d\n]*\s\d{{1,3}} \d{{3}}[.,]\d{{2}}(?!\d)",
    re.IGNORECASE | re.MULTILINE,
)
_CLEAR_MARK_GROUPS = re.compile(r"(?<![\d.,])\d{1,3}(?:(?:,\d{2,3})*,\d{3}\.|(?:\.\d{3})+,)\d{2}(?!\d)")


def detect_style(text: str) -> NumberStyle:
    """Collect the unambiguous evidence about number formats in ``text``."""
    return NumberStyle(
        decimal_comma=_DECIMAL_COMMA.search(text) is not None,
        space_groups=_CLEAR_SPACE_GROUPS.search(text) is not None,
        mark_groups=_CLEAR_MARK_GROUPS.search(text) is not None,
    )


_POINT_THEN_THREE = re.compile(r"[1-9]\d{0,2}\.\d{3}")
_COMMA_THEN_THREE = re.compile(r"[1-9]\d{0,2},\d{3}")


def ambiguity(text: str, style: NumberStyle) -> str | None:
    """Explain how an ambiguous number was read, or return ``None`` if it is clear.

    ``1.234`` keeps its documented meaning (a decimal point) unless the
    document uses decimal commas, where it is read as 1234 without a warning.
    ``1,234`` stays a thousands separator; that is only doubtful in a document
    that otherwise uses decimal commas.
    """
    match = _NUMBER.search(text)
    digits = match.group(0) if match else ""
    if _POINT_THEN_THREE.fullmatch(digits):
        if style.decimal_comma:
            return None  # the document writes 2.500,00, so the point groups thousands
        other = digits.replace(".", "")
        return f"{digits!r} is ambiguous; read as {digits} (decimal point), not {other}"
    if style.decimal_comma and _COMMA_THEN_THREE.fullmatch(digits):
        value, other = digits.replace(",", ""), digits.replace(",", ".")
        return f"{digits!r} is ambiguous; read as {value} (thousands separator), not {other}"
    return None


def mark_fixed_groups(text: str) -> str:
    """Mark non-breaking spaces that group thousands; other ones become plain spaces."""
    marked = _FIXED_GROUPS.sub(lambda m: re.sub(rf"[{_FIXED_SPACES}]", GROUP_MARK, m.group(0)), text)
    return plain_spaces(marked)


def mark_plain_groups(text: str) -> str:
    """Mark ordinary spaces that group thousands (``1 234,56``)."""
    return _PLAIN_GROUPS.sub(lambda m: m.group(0).replace(" ", GROUP_MARK), text)


def plain_spaces(text: str) -> str:
    """Turn non-breaking and thin spaces into ordinary ones."""
    return re.sub(rf"[{_FIXED_SPACES}]", " ", text)


def detect_currency(text: str) -> str | None:
    """Return an ISO currency code for the document, or ``None`` if it names none or leaves it open.

    The evidence is asked in this order, and the first answer counts:

    1. the totals: a code (``Total NOK 51 000,63``, ``$50.00 (CAD)``), a dollar sign with its
       country (``AU$50.00``) or a symbol;
    2. what the invoice states: ``Currency: XXX``, then ``All amounts in XXX``;
    3. the header of the item table: ``Amount AUD``;
    4. the amounts in the rows, without those in the text of a description;
    5. other amounts above the last total, and a code alone in a column;
    6. the remarks: what follows the last total, and sentences above the items.

    A ``$``, a yen sign or ``Rs`` at the totals is half an answer: the next steps can say that it
    is CAD, CNY or PKR. If none does it is USD, JPY or INR, which are assumptions. An amount
    that is marked as converted or accepted (``approx. USD 735.00``) never counts, nor does a
    code inside ordinary text (``CAD drafting``, ``RON SMITH``). Evidence that is equally
    good for two currencies gives ``None``.
    """
    totals, header, rows, other, remarks = _regions(text)
    named, sign = _currency_of_totals(totals, rows)
    if len(named) == 1:
        return named.pop()
    stated, doubtful = _stated_currencies(text, sign)
    in_words = _in_words(text)
    columns = {code for line in header for code in _column_currencies(line)}
    in_rows, partly, sign_of_rows, plain = _currency_of_rows(rows, sign)
    if named:  # two currencies at the totals: the rest of the invoice has to tell them apart
        in_words = _in_words("\n".join(line for line in text.split("\n") if not _TOTAL_CELL.search(line)))
        settled = next((found & named for found in (stated, in_words, columns, in_rows) if found & named), set())
        return settled.pop() if len(settled) == 1 else None

    for found in (stated, in_words, columns):
        if found is not stated:
            found = {code for code in found if _fits(code, sign)}
        if found:
            code = found.pop()
            agree = code in in_rows or (_fits(code, sign_of_rows) if sign_of_rows else not in_rows)
            return code if not found and agree else None
    if in_rows or partly:
        # With "$" at the totals, one row in "A$" among others without a currency leaves it open.
        doubt = sign is not None and (plain or not in_rows) and {*in_rows, *partly} != {sign}
        found = in_rows or partly
        return None if doubt or len(found) > 1 else found.pop()
    sign = sign or sign_of_rows

    goods = _GOODS.sub(lambda match: match[1] or match[2] or " ", "\n".join(other))
    codes, symbols = _marks(goods)
    codes = [code for code in codes if _fits(code, sign)]
    if codes:
        code = _most_frequent(codes)
        if sign or not symbols or _fits(code, _most_frequent(symbols)) or codes.count(code) >= len(symbols):
            return code
    sign = sign or (_most_frequent(symbols) if symbols else None)
    alone = {code for code in _alone(text) if _fits(code, sign)}
    if alone and sign not in alone:
        return alone.pop() if len(alone) == 1 else None
    if any(code != sign and _fits(code, sign) for code in doubtful) or _is_converted_to(text, sign):
        return None
    return _currency_of_remarks(totals, remarks, sign)


def _most_frequent(codes: list[str]) -> str:
    return max(dict.fromkeys(codes), key=codes.count)


def _leaders(weights: Counter[str]) -> list[str]:
    """Return the currencies with the highest weight."""
    return [code for code, weight in weights.items() if weight == max(weights.values())]


def _fits(code: str, sign: str | None) -> bool:
    """Whether amounts in ``code`` can have the symbol whose usual currency is ``sign``: CAD fits ``$`` (USD)."""
    return sign is None or code == sign or code in _SHARED_SYMBOLS.get(sign, set())


def _marks(text: str) -> tuple[list[str], list[str]]:
    """Return the currencies that the amounts in ``text`` name, and those of signs like ``$`` that several share."""
    named = _codes_by_amount(text)
    signs: list[str] = []
    named += [_DOLLARS[dollar] for dollar in _DOLLAR.findall(text)]
    for code in _symbols(_DOLLAR.sub(" ", text)):
        (signs if code in _SHARED_SYMBOLS else named).append(code)
    return named, signs


def names_other_currency(amount: str, currency: str | None) -> bool:
    """Whether ``amount`` has a code or symbol that cannot stand for ``currency``."""
    named, signs = _marks(amount)
    if currency is None or not (named or signs):
        return False
    return currency not in named if named else not any(_fits(currency, sign) for sign in signs)


def _currency_of_totals(totals: list[str], rows: list[str]) -> tuple[set[str], str | None]:
    """Return the currencies the totals name, and the usual one of their sign if that is all they have.

    Two currencies mean that the totals leave it open.
    """
    weights: Counter[str] = Counter()
    signs: Counter[str] = Counter()
    for line in totals:
        named, shared = _marks(line)
        codes = Counter(_codes_by_amount(line))
        weights.update(codes | (Counter(named) - codes))  # "GBP \u00a350.00" names the pound once
        signs.update(shared)
    others = {sign: weight for sign, weight in signs.items() if not any(_fits(code, sign) for code in weights)}
    if weights:
        weights.update(others)
    if not weights:
        leaders = _leaders(signs)
        return (set(), leaders[0]) if len(leaders) == 1 else (set(leaders), None)
    found = _leaders(weights)
    if len(found) == 1:
        if found[0] in others:
            return set(), found[0]
        if "USD" in signs and found[0] != "USD" and _is_conversion_of_dollars(totals, found[0]):
            in_dollars = any(_mark_of_row(line) == ("$", True) for line in rows)
            return (set(), "USD") if in_dollars else ({found[0], "USD"}, None)
    return set(found), None


def _is_conversion_of_dollars(totals: list[str], code: str) -> bool:
    """Whether ``Total AU$150.00`` stands below ``Total $100.00`` with another amount."""
    lines = [line for line in totals if not _SUBTOTAL.match(line)]
    if code in _codes_by_amount("\n".join(totals)):
        return False
    bare = [line for line in lines if "$" in _DOLLAR.sub(" ", line)]
    named = [line for line in lines if _DOLLAR.search(line)]
    if not bare or not named or lines.index(named[0]) < lines.index(bare[0]):
        return False
    return not _figures(bare[0]) & _figures(named[0])


def _figures(text: str) -> set[Decimal]:
    """Return the value of every number in ``text``, without its sign."""
    return {value for number in _NUMBER.findall(text) if (value := parse_amount(number)) is not None}


def _long_figures(text: str) -> set[Decimal]:
    """The same for numbers with cents or three digits: "5" in two lines does not make them speak of one amount."""
    return _figures(" ".join(number for number in _NUMBER.findall(text) if re.search(r"[.,]\d\d$|\d{3}", number)))


def _stated_currencies(text: str, sign: str | None) -> tuple[set[str], set[str]]:
    """Return the currency of a line such as ``Currency: EUR``, and those such a line names for something else.

    Below the last total it is often that of a bank account, and does not count against the symbol of the totals.
    """
    last = max((match.start() for match in re.finditer(r"(?m)^.*$", text) if _TOTAL_CELL.search(match[0])), default=None)
    doubtful = set()
    for match in _STATED_CURRENCY.finditer(text):
        before = re.split(_CELL_GAP, text[text.rfind("\n", 0, match.start()) + 1 : match.start()])[-1]
        after = text[match.end() :].split("\n", 1)[0]
        code = _code_of(match[1])
        if _OTHER_CURRENCY.search(before) or re.search(r"\baccept", after, re.IGNORECASE):
            doubtful.add(code)
        elif last is None or match.start() < last or _fits(code, sign):
            return {code}, doubtful
    return set(), doubtful


def _own_lines(text: str) -> Iterator[str]:
    """Yield the lines of ``text`` that do not speak of converted or accepted amounts or of another currency."""
    for line in text.split("\n"):
        currency = re.search(r"\bcurrency\b", line, re.IGNORECASE)
        before = re.split(_CELL_GAP, line[: currency.start()])[-1] if currency else ""
        if not _CONVERSION.search(line) and not _OTHER_CURRENCY.search(before):
            yield line


def _in_words(text: str) -> set[str]:
    """Return the currency of "All amounts in CAD", or more than one if several are named equally often."""
    return set(_leaders(Counter(_code_of(name) for line in _own_lines(text) for name in _CODE_IN_WORDS.findall(line))))


def _code_of(name: str) -> str:
    """Return the ISO code of ``name``: a code, a sign such as ``A$`` or words such as "Swiss francs"."""
    for code, names in _CURRENCY_NAMES.items():
        if re.fullmatch(names, name, re.IGNORECASE):
            return code
    return _DOLLARS.get(name.upper(), name.upper())


def _alone(text: str) -> set[str]:
    """Return the code that stands alone in a column, in the same way."""
    return set(_leaders(Counter(code for line in _own_lines(text) for code in _CODE_ALONE.findall(line))))


def _column_currencies(header: str) -> set[str]:
    """Return the currencies that the header of the item table names: "Amount AUD", "Price (EUR)"."""
    marks = [mark for groups in _COLUMN_CURRENCY.findall(header) for mark in groups if mark]
    return {_DOLLARS.get(mark) or CURRENCY_SYMBOLS.get(mark) or mark for mark in marks if mark not in ("$", "\u00a5", "\u20b9")}


def _currency_of_rows(rows: list[str], sign: str | None) -> tuple[set[str], set[str], str | None, bool]:
    """Return the currencies that the amounts of the rows name, those of other cells only, and the sign of the rows.

    ``sign`` is that of the totals. When rows have it too, a row in ``A$`` among them is the exception.
    The last value says whether there are amounts without a currency.
    """
    marks = [mark for line in rows if (mark := _mark_of_row(line))]
    named = Counter(mark for mark, sure in marks if sure and mark and mark not in CURRENCY_SYMBOLS)
    partly = {mark for mark, sure in marks if not sure and mark not in CURRENCY_SYMBOLS}
    signs = Counter(CURRENCY_SYMBOLS[mark] for mark, _ in marks if mark in CURRENCY_SYMBOLS)
    plain = any(not mark or not sure for mark, sure in marks)
    if sign:
        if sign in signs:
            return set(), set(), sign, False
        return {code for code in named if _fits(code, sign)}, {code for code in partly if _fits(code, sign)}, None, plain
    if signs:
        own = _most_frequent(list(signs.elements()))
        if signs[own] >= max(named.values(), default=0) or all(_fits(code, own) for code in named):
            return set(), set(), own, False
    return set(_leaders(named)), partly, None, plain


def _mark_of_row(line: str) -> tuple[str, bool] | None:
    """Return the code or sign of the amount of a row, ``""`` if it has none, or ``None`` if there is no amount.

    The amount is the last number in a cell of its own, or at the end of the line. One inside a
    description ("Adobe licence USD 120.00   95.00") does not count. With ``False`` the
    mark is that of another cell, such as the unit price, and the amount has none.
    """
    cells = [cell for part in re.split(_CELL_GAP, _without_conversion(line) or line) if (cell := part.strip())]
    alone = [cell for cell in cells if _AMOUNT_ONLY.fullmatch(cell) and re.search(r"\d", cell)]
    if alone:
        last = next((cell for cell in reversed(alone) if _mark(cell) or _CENTS.search(cell)), alone[-1])
        marked = next((mark for cell in reversed(alone) if (mark := _mark(cell))), "")
        return (marked, last == alone[-1] or bool(_mark(last))) if marked or len(cells) > 1 else None
    for number in reversed(list(_AMOUNT.finditer(cells[-1]))) if cells else ():
        code = re.search(rf"\b{_CODE_GROUP}[ ]?$", cells[-1][: number.start()])
        amount = cells[-1][code.start() if code else number.start() :]
        if _AMOUNT_ONLY.fullmatch(amount) and (_mark(amount) or _CENTS.search(amount)):
            return _mark(amount), True
        break
    return None


def _names_currency(line: str) -> bool:
    """Whether ``line`` ends with an amount that has a currency."""
    mark = _mark_of_row(line)
    return mark is not None and mark[0] != ""


def _mark(amount: str) -> str:
    """Return the code of the currency of ``amount``, or its sign if several currencies share it."""
    named, signs = _marks(amount)
    if named:
        return named[0]
    return next((symbol for symbol, code in CURRENCY_SYMBOLS.items() if signs and code == signs[0]), "")


def _regions(text: str) -> tuple[list[str], list[str], list[str], list[str], list[str]]:
    """Return the lines of the totals, the table header, the rows, the rest of the invoice and its remarks.

    A remark is what follows the last total, and a sentence with an amount above the item table.
    """
    lines = text.split("\n")
    cells = [_TOTAL_CELL.search(line) for line in lines]
    last = max((index for index, cell in enumerate(cells) if cell), default=len(lines))
    headers = [index for index, line in enumerate(lines) if _TABLE_HEADER.match(line)]
    first = headers[0] if headers else 0
    totals: list[str] = []
    rows: list[str] = []
    other: list[str] = []
    remarks: list[str] = []
    for index, (line, cell) in enumerate(zip(lines, cells, strict=True)):
        rest = line
        if cell:
            totals.append(line[cell.end() :])
            rest = line[: cell.end()]
        charge = _TOTALS_ROW.match(rest)
        if (index > last and not charge) or ((index < first or cell) and _is_sentence(rest)):
            remarks.append(rest)
        elif not cell and not charge and (index > first if headers else _names_currency(rest)):
            rows.append(rest)
        else:
            other.append(rest)
    without = [_without_conversion(total) for total in totals]
    if not any(any(_marks(total)) for total in without):
        without = [own or total for own, total in zip(without, totals, strict=True)]
    return without, [lines[index] for index in headers], rows, other, remarks


def _is_sentence(line: str) -> bool:
    """Whether an amount stands among the words of ``line`` and not in a column or after a label."""
    return any(
        re.search(r"\d", part)
        and not re.match(rf"\W*{_MONEY_WORD}\b", part, re.IGNORECASE)
        and len(re.findall(r"[^\W\d_]{2,}", re.sub(rf"\b{_CODE_GROUP}\b", " ", part))) > 1
        for part in re.split(r"\s{2,}|\t|\|", line)
    )


def _without_conversion(line: str) -> str:
    """Return ``line`` without the same amount in another currency: "CAD 50.00 (approx. USD 36.50)".

    The result is empty if the whole line is about one, as in "USD 36.50 (approx.)".
    """
    kept = ""
    for part in _LINE_PARTS.split(line):
        if found := _CONVERSION.search(part):
            before, after = part[: found.start()], part[found.end() :]
            if not re.search(r"\d", part):
                return ""
            if not re.search(r"\d", after) or not (_SURE_AMOUNT.search(before) or re.search(r"\d{3,}\W*$", before)):
                continue
            part = before
        elif part[:1] in ("(", "[", "=") and _is_other_amount(part, kept[-_LENGTH_BEFORE:]):
            continue
        kept += part
    return kept if re.search(r"\d", kept) else ""


def own_amount(line: str) -> str:
    """Return ``line`` without a repetition of its amount, as in "CAD 50.00 (approx. USD 36.50)" or "$50.00 (CAD 50.00)"."""
    own = _without_conversion(line)
    for bracket in reversed(list(re.finditer(r"[(\[][^()\[\]]*\d[^()\[\]]*[)\]]", own))):
        before = own[max(0, bracket.start() - _LENGTH_BEFORE) : bracket.start()]
        if any(_marks(bracket[0])) and _SURE_AMOUNT.search(before) and _figures(bracket[0]) <= _figures(before):
            own = own[: bracket.start()] + own[bracket.end() :]
    return own if _SURE_AMOUNT.search(own) or re.search(r"\s\d[\d.,]*\W*$", own) else line


def _is_other_amount(part: str, before: str) -> bool:
    """Whether ``part`` is a bracket such as "(USD 127.00)" after an amount in another currency."""
    named, signs = _marks(part)
    if not (named or signs):
        return False
    own, own_signs = _marks(before)
    if not _SURE_AMOUNT.search(before) or _figures(part) & _figures(before):
        return False
    if own:
        return not any(code in own for code in named) and not any(_fits(code, sign) for code in own for sign in signs)
    if own_signs and not any(code in own_signs for code in named + signs):
        return True
    # "$50.00 (USD 36.50)": the dollar of the invoice is another one.
    return not any(code in own_signs for code in signs) and not re.search(r"\b(?:incl\w*|of\s+which|thereof|contains|vat|gst|hst|tax)\b", part, re.IGNORECASE)


def _is_converted_to(text: str, sign: str | None) -> bool:
    """Whether a total such as ``$50.00 (USD 36.50)`` says that its ``$`` is not the US dollar."""
    for line in text.split("\n"):
        if sign and _TOTAL_CELL.search(line) and (own := _without_conversion(line)):
            converted = line.replace(own.rstrip(), "", 1)
            if sign in _marks(converted)[0] and sign not in _marks(own)[0] and not _figures(own) & _figures(converted):
                return True
    return False


def _currency_of_remarks(totals: list[str], remarks: list[str], sign: str | None) -> str | None:
    """Return the currency when the totals have at most a sign like ``$`` and only the remarks name a code.

    A remark about the total ("Please pay CAD 50.00") says which dollars they are. With another
    amount it may be a fee abroad, or the currency of the invoice: that stays open.
    """
    amounts = _long_figures("\n".join(totals))
    lines = []
    for line in _own_lines("\n".join(remarks)):
        named, signs = _marks(line)
        lines.append((line, {code for code in (named if sign else named or signs) if _fits(code, sign)}))
    of_total = {code for line, codes in lines if amounts & _long_figures(line) for code in codes}
    if len(of_total) == 1:
        return of_total.pop()
    codes = {code for _, found in lines for code in found}
    return sign if sign in codes or not codes else None


def _codes_by_amount(text: str) -> list[str]:
    codes = [code for groups in _CODE_BY_AMOUNT.findall(text) for code in groups if code]
    return codes + _CODE_THEN_SYMBOL.findall(text) + ["CAD"] * len(_CANADIAN.findall(text))


def _symbols(text: str) -> list[str]:
    """Return the currency of every symbol in ``text``."""
    symbols = [_DOLLARS[dollar] for dollar in _DOLLAR.findall(text)]
    rest = _DOLLAR.sub(" ", text)
    for symbol, code in CURRENCY_SYMBOLS.items():
        symbols += [code] * rest.count(symbol)
    return symbols + ["INR"] * len(_RUPEES.findall(rest))
