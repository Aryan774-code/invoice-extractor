"""Field extraction: turn the text of one invoice into an :class:`Invoice`.

Everything here is regular expressions and layout heuristics. There is no
machine learning and no network access; the trade-off is that unusual layouts
are missed, which the validation step reports as warnings.
"""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import date

from invoice_extractor.amounts import (
    GROUP_MARK,
    PAGE_MARK,
    detect_currency,
    detect_style,
    mark_fixed_groups,
    minor_unit,
    plain_spaces,
)
from invoice_extractor.dates import ParsedDate, parse_date
from invoice_extractor.items import RULE_LINE, find_line_items
from invoice_extractor.models import Invoice
from invoice_extractor.totals import find_totals
from invoice_extractor.validate import validate_invoice
from invoice_extractor.withholding import read_withholding

#: Longer runs of spaces are shortened to this, and longer lines are cut.
MAX_GAP = 60
MAX_LINE_LENGTH = 1000

_WIDE_GAP = re.compile(r"\s{2,}|\t")
#: ``12,345``: a comma that groups thousands.
_COMMA_GROUPS = re.compile(r"(?<![\d.,])\d{1,3}(?:,\d{3})+(?![\d,])")
_TOKEN = r"([A-Z0-9][A-Z0-9\-/_.]*)"
_NUMBER_LABELLED = re.compile(
    rf"\b(?:invoice|inv)\.?\s*(?:number|num\.?|no\.?|#|id)[ \t]*[:#]?[ \t]*{_TOKEN}", re.IGNORECASE
)
_NUMBER_LOOSE = re.compile(rf"\binvoice[ \t]*[:#]?[ \t]*{_TOKEN}", re.IGNORECASE)
_LABEL_ALONE = re.compile(r"^(?:invoice|inv)\.?\s*(?:number|num\.?|no\.?|#|id)\s*[:#]?$", re.IGNORECASE)
_TITLE_ALONE = re.compile(r"^(?:tax\s+)?invoice\s*[:#]?$", re.IGNORECASE)
#: The same three for a credit note, whose own number counts, not the invoice it refers to.
_CREDIT = r"credit[ \t]+(?:note|memo)"
_CREDIT_LABELLED = re.compile(
    rf"\b{_CREDIT}\.?[ \t]*(?:number|num\.?|no\.?|#|id)[ \t]*[:#]?[ \t]*{_TOKEN}", re.IGNORECASE
)
_CREDIT_LOOSE = re.compile(rf"\b{_CREDIT}[ \t]*[:#]?[ \t]*{_TOKEN}", re.IGNORECASE)
_CREDIT_LABEL_ALONE = re.compile(rf"^{_CREDIT}\.?\s*(?:number|num\.?|no\.?|#|id)\s*[:#]?$", re.IGNORECASE)
_CREDIT_TITLE_ALONE = re.compile(rf"^(?:tax\s+)?{_CREDIT}\s*[:#]?$", re.IGNORECASE)
#: A line whose first column is the title "Credit Note", alone or with a number
#: or date, makes the document one. "Credit note CN-9 applied" on an invoice does not.
_CREDIT_TITLE = re.compile(
    rf"^(?:tax\s+)?{_CREDIT}\s*(?:(?:number|num|no|id|date)\b.*|[:#].*|\S*\d\S*)?$", re.IGNORECASE
)
_NUMBER_BELOW = re.compile(rf"^#?{_TOKEN}(?=\s|$)", re.IGNORECASE)

_INVOICE_DATE = re.compile(
    r"\b(?:invoice date|issue date|date of issue|date issued|issued(?: on)?)\s*[:\-]?\s*",
    re.IGNORECASE,
)
#: "Date" on its own, not "Order Date" or "Delivery date". Tried last.
_PLAIN_DATE = re.compile(
    r"(?P<other>\b(?:due|order|ordered|delivery|ship|shipping|shipment|shipped|dispatch|payment|paid|service"
    r"|supply|start|end|expiry|expiration|valid|print|printed|po|purchase|quote|contract|to|until)\s+)?"
    r"\bdated?\s*[:\-]?\s*",
    re.IGNORECASE,
)
_DUE_DATE = re.compile(
    r"\b(?:due date|payment due(?: date)?|pay(?:able)? by|due(?: by| on)?)\s*[:\-]?\s*",
    re.IGNORECASE,
)

_VENDOR = re.compile(r"^\s*(?:from|vendor|seller|supplier|issued by|billed by)\s*:\s*(.+)$", re.IGNORECASE)
_CUSTOMER = re.compile(
    r"^\s*(?:(?:bill(?:ed)? to|invoice to|sold to)\b"
    r"|(?:customer|client|buyer)\b(?!\s*(?:no|number|num|id|ref\w*|code|account|vat|gst\w*|tax|po|order|phone|tel"
    r"|e-?mail|contact|services?)\b|\s*#|['\u2019]))\s*:?\s*(.*)$",
    re.IGNORECASE,
)
#: A bare "To: Example Corp". Only used when no other customer label is found.
_PLAIN_TO = re.compile(r"^\s*to\s*:\s*(.+)$", re.IGNORECASE)
_OTHER_PARTY = re.compile(r"^(?:ship|deliver|bill|sold)\w*\s+to\b|:$", re.IGNORECASE)
_TITLE = re.compile(
    r"^\s*(?:(?:(?:tax|sales|commercial|pro\s?-?forma)\s+)?invoice(?:\s*(?:(?:number|no|num|id)\b|#|\d).*)?"
    r"|credit\s+(?:note|memo)(?:\s*(?:(?:number|no)\b|#|\d).*)?|page\s+\d+(?:\s+of\s+\d+)?)\s*$",
    re.IGNORECASE,
)


def _value_below(lines: list[str], index: int, column: int) -> str:
    """Return the text under column ``column`` of line ``index``, or ``""``.

    The next non-blank line must have as many columns as this one, or the label
    must be in the first column.
    """
    below = next((line for line in lines[index + 1 :] if line.strip()), "")
    cells, labels = _WIDE_GAP.split(below.strip()), _WIDE_GAP.split(lines[index].strip())
    if len(cells) == len(labels) or column == 0:
        return cells[column].strip()
    return ""


def _number_in(cell: str) -> str | None:
    """Return the invoice number ``cell`` consists of, or starts with if it has letters.

    "14 Harbour Lane" and "2026-12-01" below the word "INVOICE" are not one.
    """
    match = _NUMBER_BELOW.match(cell)
    if match is None or parse_date(cell) is not None:
        return None
    token = match[1].rstrip(".-/_")
    has_letter = any(ch.isalpha() for ch in token)
    is_whole = match.end() == len(cell)
    return token if any(ch.isdigit() for ch in token) and (is_whole or has_letter) else None


def _find_invoice_number(lines: list[str], credit_note: bool = False) -> str | None:
    """Return the document's number; on a credit note its own number is tried first."""
    searches = [(_NUMBER_LABELLED, _LABEL_ALONE), (_NUMBER_LOOSE, _TITLE_ALONE)]
    if credit_note:
        searches[:0] = [(_CREDIT_LABELLED, _CREDIT_LABEL_ALONE), (_CREDIT_LOOSE, _CREDIT_TITLE_ALONE)]
    loose = (_NUMBER_LOOSE, _CREDIT_LOOSE)
    for pattern, alone in searches:
        for line in lines:
            for match in pattern.finditer(line):
                token = match.group(1).rstrip(".-/_")
                is_date = pattern in loose and parse_date(token) is not None
                if any(ch.isdigit() for ch in token) and not is_date:
                    return token
        for index, line in enumerate(lines):
            for column, cell in enumerate(_WIDE_GAP.split(line.strip())):
                if alone.match(cell) and (number := _number_in(_value_below(lines, index, column))):
                    return number
    return None


def _find_date(lines: list[str], label: re.Pattern[str], dayfirst: bool) -> ParsedDate | None:
    for index, line in enumerate(lines):
        for match in label.finditer(line):
            if match.groupdict().get("other"):
                continue
            text = line[match.end() :]
            if not text.strip() or line[: match.end()].endswith(("  ", "\t")):
                # Nothing right after the label: look below it, then further right.
                column = len(_WIDE_GAP.split(line[: match.end()].strip())) - 1
                parsed = parse_date(_value_below(lines, index, column), dayfirst=dayfirst)
                if parsed is not None and parse_date(text, dayfirst=dayfirst) is None:
                    return parsed
            parsed = parse_date(text, dayfirst=dayfirst)
            if parsed is not None:
                return parsed
    return None


def _first_column(line: str) -> str:
    """Return the text before a wide gap (the left column of a two-column line)."""
    return re.split(r"\s{3,}|\t", line.strip())[0].strip()


def _find_vendor(lines: list[str]) -> str | None:
    for line in lines:
        if match := _VENDOR.match(line):
            return _first_column(match.group(1)) or None
    for line in lines:
        candidate = _first_column(line)
        if not candidate or _TITLE.match(candidate) or RULE_LINE.match(candidate):
            continue
        if ":" in candidate or not any(ch.isalpha() for ch in candidate):
            return None
        return candidate
    return None


def _find_customer(lines: list[str]) -> str | None:
    for index, line in enumerate(lines):
        match = _CUSTOMER.match(line)
        if not match:
            continue
        value = _first_column(match.group(1))
        if value and not _OTHER_PARTY.search(value):
            return value
        for following in lines[index + 1 :]:
            if following.strip():
                return _first_column(following)
        return None
    for line in lines:
        if match := _PLAIN_TO.match(line):
            value = _first_column(match.group(1))
            # "To: 2026-12-31" ends a period and "To: be collected" is a note.
            if value[:1].isupper() and parse_date(value) is None:
                return value
    return None


def extract_invoice(
    text: str,
    source: str = "",
    *,
    dayfirst: bool = False,
    today: date | None = None,
) -> Invoice:
    """Extract an :class:`Invoice` from plain text and validate it.

    ``dayfirst`` settles ambiguous numeric dates such as ``03/04/2026``.
    ``today`` is only used for the "date in the future" check and defaults to
    the current date.
    """
    text = text.removeprefix("\ufeff").replace(GROUP_MARK, " ").replace(PAGE_MARK, " ")
    # A form feed is a page break: the item table may go on below it.
    text = text.replace("\f", f"\n{PAGE_MARK}\n")
    text = re.sub(r"\r\n?|[\v\u2028\u2029]", "\n", text)
    # Very wide gaps and very long lines carry no extra meaning and make the
    # patterns slow, so both are cut down before anything is matched.
    text = re.sub(rf"[ \t]{{{MAX_GAP},}}", " " * MAX_GAP, text)
    cut = [line[:MAX_LINE_LENGTH] for line in text.split("\n")]
    too_long = len(text) - sum(map(len, cut)) - (len(cut) - 1)
    text = "\n".join(cut)
    # A typographic minus is a sign wherever it touches a number or a currency.
    text = re.sub(r"\u2212|(?<=\s)\u2013(?=[\d$\u20ac\u00a3\u20b9])", "-", text)
    marked = mark_fixed_groups(text)
    style = detect_style(marked)
    text = plain_spaces(text).replace(PAGE_MARK, "")
    lines = [line.rstrip() for line in text.split("\n")]
    invoice = Invoice(source=source)
    if too_long:
        invoice.warnings.append(
            f"lines longer than {MAX_LINE_LENGTH} characters were cut; {too_long} character(s) were not read"
        )

    if any(_CREDIT_TITLE.match(_first_column(line)) for line in lines):
        invoice.document_type = "credit_note"
    invoice.invoice_number = _find_invoice_number(lines, invoice.document_type == "credit_note")
    invoice.vendor = _find_vendor(lines)
    invoice.customer = _find_customer(lines)
    invoice.currency = detect_currency(re.sub(r" {3,}", "  ", text))

    for field_name, label in (("invoice_date", _INVOICE_DATE), ("due_date", _DUE_DATE)):
        parsed = _find_date(lines, label, dayfirst)
        if parsed is None and field_name == "invoice_date":
            parsed = _find_date(lines, _PLAIN_DATE, dayfirst)
        if parsed is None:
            continue
        setattr(invoice, field_name, parsed.value)
        if parsed.ambiguous:
            order = "day/month" if dayfirst else "month/day"
            invoice.warnings.append(
                f"{field_name} is ambiguous; read as {parsed.value.isoformat()} ({order} order)"
            )

    # Yen, won and dong have no decimals, so "1.250" is 1250 unless the commas do the grouping.
    if minor_unit(invoice.currency) == 1 and not style.decimal_comma and not _COMMA_GROUPS.search(marked):
        style = replace(style, decimal_comma=True)

    table_lines = [line.rstrip() for line in marked.split("\n")]
    invoice.line_items, item_lines = find_line_items(table_lines, style, invoice.warnings)
    rest = [line for index, line in enumerate(table_lines) if index not in item_lines and line != PAGE_MARK]
    rest = read_withholding(table_lines, rest, invoice, style)
    find_totals(rest, invoice, style)
    invoice.warnings.extend(validate_invoice(invoice, today=today))
    return invoice
