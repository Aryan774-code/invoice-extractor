"""Parsing of money amounts and currency detection."""

from __future__ import annotations

import re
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

_EXPLICIT_CURRENCY = re.compile(rf"\bcurrency\s*[:\-]?\s*({_CODE_GROUP})\b", re.IGNORECASE)
#: Words that an ISO code may follow to name the currency of the amounts:
#: "Amount (CAD)", "Total in EUR", "All prices are in CHF".
_MONEY_WORD = (
    r"(?:amounts?|totals?|sub-?totals?|prices?|values?|rates?|costs?|charges?|fees?|figures"
    r"|due|payable|balance|tax|vat|gst|invoiced|billed|quoted|stated|shown)"
)
_CODE_BY_AMOUNT = re.compile(
    # "CAD 50.00", "CAD $50.00", "CAD -$50.00"
    rf"\b({_CODE_GROUP})\s?-?(?:{SYMBOL_CLASS}\s?)?-?(?=\d)|(?:(?<=\d)|(?<=\d[)\-]))\s?({_CODE_GROUP})\b"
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
#: A code named in words, or alone in a cell ("Amount    EUR"). A code inside
#: ordinary text ("CAD drafting", "RON SMITH") says nothing about the currency.
_CODE_NAMED = re.compile(
    rf"(?i:\b{_MONEY_WORD}\b[^.\n\d]{{0,24}}?\bin[ \t]+)({'|'.join(CURRENCY_CODES)})\b"
    rf"|(?:^|\t|\||[ ]{{2}})[ ]*({'|'.join(CURRENCY_CODES)})[ ]*(?=$|\t|\||[ ]{{2}})",
    re.MULTILINE,
)
#: The label of a total, where the currency of the document stands.
_TOTAL_LABEL = r"(?:sub[ -]?|grand |invoice )?(?:total|amount (?:due|payable|to pay)|balance due)\b"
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
#: "Equivalent to CAD 1,350.00", "(approx. USD 735.00)": an amount in another currency than that of the invoice.
_CONVERSION = re.compile(
    r"\b(?:equivalents?|equiv|equals|approx\w*|convert\w*|conversions?|exchange|fx|for (?:information|reference))\b|[\u2248~]",
    re.IGNORECASE,
)
_SUBTOTAL = re.compile(r"[ \t|]*sub", re.IGNORECASE)
_DOLLAR = re.compile(rf"\b({_DOLLAR_GROUP})")
_RUPEES = re.compile(r"\bRs\.?\s?(?=-?\d)", re.IGNORECASE)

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


def _most_frequent(codes: list[str]) -> str:
    return max(dict.fromkeys(codes), key=codes.count)


def detect_currency(text: str) -> str | None:
    """Return an ISO currency code for the document, or ``None``.

    Order of preference: an explicit ``Currency: XXX`` line, the most frequent
    ISO code written next to an amount or in brackets after a money word
    (``Amount (CAD)``) or between such a word and its amount (``Total NOK 51 000,63``,
    ``Amount to pay NOK 51 000,63``),
    then the most frequent currency symbol. The totals decide before the rest of the
    invoice, and that before its remarks. Totals in two currencies, neither of which is
    used more, give ``None``. When the amounts have a symbol that
    the code cannot stand for, the one of them in the totals counts, and then the
    more frequent one: ``USD 15`` in a remark does not make an invoice in pounds
    one in dollars. A code named in
    words (``all amounts in CAD``) or standing alone in a column is used when
    there is no symbol or when the symbol can stand for it (``$`` and CAD). A
    code inside ordinary text (``CAD drafting``, ``RON SMITH``) is ignored. A
    bare ``$`` is reported as USD and ``Rs`` as INR, which are assumptions. If only a
    remark names another currency with that symbol (``Late fee CAD 20``), the result is ``None``.
    """
    explicit = _EXPLICIT_CURRENCY.search(text)
    if explicit:
        return explicit.group(1).upper()

    totals, body, remarks = _regions(text)
    total_codes, body_codes = _codes_by_amount(totals), _codes_by_amount(body)
    by_amount = total_codes + body_codes or _codes_by_amount(remarks)
    symbols = _symbols(f"{totals}\n{body}") or _symbols(remarks)
    by_symbol = _most_frequent(symbols) if symbols else None
    if by_symbol in _DOLLARS.values():
        by_symbol = _dollars_of_total(totals) or by_symbol
    shared = _SHARED_SYMBOLS.get(by_symbol or "", set())
    only_in_remarks = not total_codes and not body_codes

    codes = [code for groups in _CODE_NAMED.findall(text) for code in groups if code]
    if codes and only_in_remarks:
        by_code = max(codes, key=lambda code: (codes.count(code), -_code_rank(code)))
        if by_symbol is None or by_code in shared:
            return by_code
    if not by_amount:
        return by_symbol
    named = [_DOLLARS[dollar] for dollar in _DOLLAR.findall(f"{totals}\n{body}")]  # "US$", not "$"
    if only_in_remarks and by_symbol is not None and by_symbol in named:
        return by_symbol
    if only_in_remarks and shared.intersection(by_amount):
        return _currency_of_remarks(totals, remarks, by_symbol)

    def weight(code: str) -> tuple[int, int]:
        return total_codes.count(code), by_amount.count(code)

    by_code = max(by_amount, key=lambda code: (weight(code), -_code_rank(code)))
    if any(weight(code) == weight(by_code) for code in total_codes if code != by_code):
        return None
    if by_symbol in (None, by_code) or by_code in shared:
        return by_code
    in_totals = (by_code in total_codes, by_symbol in _symbols(totals))
    if in_totals[0] != in_totals[1]:
        return by_code if in_totals[0] else by_symbol
    return by_symbol if symbols.count(by_symbol or "") > by_amount.count(by_code) else by_code


def _regions(text: str) -> tuple[str, str, str]:
    """Return the totals, the rest of the invoice and its remarks, each as lines of text.

    A remark is what follows the last total, and a sentence with an amount above the item table.
    """
    lines = text.split("\n")
    cells = [_TOTAL_CELL.search(line) for line in lines]
    last = max((index for index, cell in enumerate(cells) if cell), default=len(lines))
    header = next((index for index, line in enumerate(lines) if _TABLE_HEADER.match(line)), 0)
    totals: list[str] = []
    body: list[str] = []
    remarks: list[str] = []
    for index, (line, cell) in enumerate(zip(lines, cells, strict=True)):
        rest = line
        if cell:
            totals.append(line[cell.end() :])
            rest = line[: cell.end()]
        after = index > last and not _TOTALS_ROW.match(rest)
        sentence = (index < header or cell is not None) and _is_sentence(rest)
        (remarks if after or sentence else body).append(rest)
    without = [_without_conversion(total) for total in totals]
    if any(_codes_by_amount(total) or _symbols(total) for total in without):
        totals = without
    return "\n".join(totals), "\n".join(body), "\n".join(remarks)


def _is_sentence(line: str) -> bool:
    """Whether an amount stands among the words of ``line`` and not in a column or after a label."""
    return any(
        re.search(r"\d", part)
        and not re.match(rf"\W*{_MONEY_WORD}\b", part, re.IGNORECASE)
        and len(re.findall(r"[^\W\d_]{2,}", re.sub(rf"\b{_CODE_GROUP}\b", " ", part))) > 1
        for part in re.split(r"\s{2,}|\t|\|", line)
    )


def _without_conversion(total: str) -> str:
    """Return the line of a total without the same amount in another currency."""
    found = _CONVERSION.search(total)
    if found is None:
        return total
    before, after = total[: found.start()], total[found.end() :]
    # "CAD 50.00 (approx. USD 36.50)" begins with the amount of the invoice, "USD 36.50 (approx.)" does not.
    return before if re.search(r"\d", before) and re.search(r"\d", after) else ""


def _currency_of_remarks(totals: str, remarks: str, by_symbol: str | None) -> str | None:
    """Return the currency when the totals have a symbol like ``$`` and only the remarks name a code.

    A remark about the total ("Please pay CAD 50.00") says which dollars they are. With another
    amount it may be a fee abroad, or the currency of the invoice: that stays open.
    """
    amounts = set(re.findall(r"\d[\d,]*\.\d\d", totals))
    lines = [line for line in remarks.split("\n") if not _CONVERSION.search(line)]
    codes = {code for line in lines for code in _codes_by_amount(line)}
    of_total = {
        code for line in lines if amounts & set(re.findall(r"\d[\d,]*\.\d\d", line)) for code in _codes_by_amount(line)
    }
    if len(of_total) == 1:
        return of_total.pop()
    return by_symbol if by_symbol in codes or not codes & _SHARED_SYMBOLS.get(by_symbol or "", set()) else None


def _codes_by_amount(text: str) -> list[str]:
    codes = [code for groups in _CODE_BY_AMOUNT.findall(text) for code in groups if code]
    return codes + _CODE_THEN_SYMBOL.findall(text) + ["CAD"] * len(_CANADIAN.findall(text))


def _dollars_of_total(totals: str) -> str | None:
    """Return the currency of a total such as ``AU$50.00``: it says what the bare ``$`` of the items is.

    A total with a bare ``$`` as well leaves that open, as the other one can be a conversion.
    """
    lines = [line for line in totals.split("\n") if not _SUBTOTAL.match(line)]
    named = {_DOLLARS[dollar] for line in lines for dollar in _DOLLAR.findall(line)}
    bare = any("$" in _DOLLAR.sub(" ", line) for line in lines)
    return named.pop() if len(named) == 1 and not bare else None


def _symbols(text: str) -> list[str]:
    """Return the currency of every symbol in ``text``."""
    symbols = [_DOLLARS[dollar] for dollar in _DOLLAR.findall(text)]
    rest = _DOLLAR.sub(" ", text)
    for symbol, code in CURRENCY_SYMBOLS.items():
        symbols += [code] * rest.count(symbol)
    return symbols + ["INR"] * len(_RUPEES.findall(rest))


def _code_rank(code: str) -> int:
    return (CURRENCY_CODES + _WORDLIKE_CODES).index(code)
