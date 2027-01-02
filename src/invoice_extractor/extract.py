"""Field extraction: turn the text of one invoice into an :class:`Invoice`.

Everything here is regular expressions and layout heuristics. There is no
machine learning and no network access; the trade-off is that unusual layouts
are missed, which the validation step reports as warnings.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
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
from invoice_extractor.dates import ParsedDate, is_period, parse_date
from invoice_extractor.items import RULE_LINE, find_line_items, lines_above_table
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
#: The rest of a number printed in groups, "2026 0042", when nothing else stands in the column.
_MORE_DIGITS = re.compile(r"(?: \d{2,})+(?=\s{2,}|\s*$)")
_LABEL_ALONE = re.compile(r"^(?:invoice|inv)\.?\s*(?:number|num\.?|no\.?|#|id)\s*[:#]?$", re.IGNORECASE)
_TITLE_ALONE = re.compile(r"^(?:tax\s+)?invoice\s*[:#]?$", re.IGNORECASE)
#: The same three for a credit note, whose own number counts, not the invoice it refers to.
_CREDIT = r"credit[ \t]+(?:note|memo)"
_CREDIT_LABELLED = re.compile(
    rf"\b{_CREDIT}\.?[ \t]*(?:number|num\.?|no\.?|#|id|ref(?:erence)?\.?)[ \t]*[:#]?[ \t]*{_TOKEN}", re.IGNORECASE
)
_CREDIT_LOOSE = re.compile(rf"\b{_CREDIT}[ \t]*[:#]?[ \t]*{_TOKEN}", re.IGNORECASE)
_CREDIT_LABEL_ALONE = re.compile(
    rf"^{_CREDIT}\.?\s*(?:number|num\.?|no\.?|#|id|ref(?:erence)?\.?)\s*[:#]?$", re.IGNORECASE
)
#: "Number: CN-7", "Document No: CN-7" at the start of a column: no word says whose number it is.
_PLAIN_NUMBER = re.compile(r"^(?:document\s+|doc\.?\s+|note\s+)?(?:number|num\.?|no\.?)\s*[:#]\s*(.*)$", re.IGNORECASE)
_CREDIT_TITLE_ALONE = re.compile(rf"^(?:tax\s+)?{_CREDIT}\s*[:#]?$", re.IGNORECASE)
#: "INVOICE (ORIGINAL FOR RECIPIENT)", "INVOICE - COPY"
_COPY = r"[(/\-\u2013\u2014]\s*(?:original|duplicate|triplicate|copy)\b.*"
#: A line whose first column is the title "Credit Note", alone or with a number
#: or date, makes the document one. "Credit note CN-9 applied" on an invoice does not.
_CREDIT_TITLE = re.compile(
    rf"^(?:tax\s+)?{_CREDIT}\s*(?:(?:number|num|no|id|date)\b.*|[:#].*|\S*\d\S*|{_COPY})?$", re.IGNORECASE
)
_NUMBER_BELOW = re.compile(rf"^#?{_TOKEN}(?=\s|$)", re.IGNORECASE)

_INVOICE_DATE = re.compile(
    r"\b(?:invoice date|issue date|date of issue|date issued|issued(?: on)?)\s*[:\-]?\s*",
    re.IGNORECASE,
)
#: The dates a credit note calls its own. Its "Invoice Date" can be that of the invoice it corrects.
_CREDIT_DATE = re.compile(
    rf"\b(?:{_CREDIT}[ \t]+dated?|credit date|issue date|date of issue|date issued|issued(?: on)?)\s*[:\-]?\s*",
    re.IGNORECASE,
)
_CORRECTED = (
    r"(?:original|previous|against|ref(?:erence|ers|erring)?|correct(?:s|ed|ing|ion)?|relat(?:es|ed|ing)"
    r"|regarding|respect)\b"
)
#: What stands before a date of another document: "Original invoice", "Against Invoice No: 7", "Invoice".
_REFERS = re.compile(rf"\b(?:{_CORRECTED}|invoice\b[^()]*\d)[^()]*$|\binvoice\s+$", re.IGNORECASE)
#: The same before the number of an invoice. A digit in between belongs to something else.
_REFERS_TO_NUMBER = re.compile(rf"\b{_CORRECTED}[^()\d]*$", re.IGNORECASE)
#: Another document and its number: "Your order 4711", "PO No: 88", "Original invoice INV-1".
#: The number follows at once, so "Mail Order House, 12 High Street" is none.
_OTHER_DOCUMENT = re.compile(
    r"\b(?:orders?|p\.?o|quot(?:e|ation)|estimate|offer|proposal|(?:delivery|dispatch|despatch)\s+note|contract"
    r"|agreement|pro\s?-?forma(?:\s+invoice)?"
    r"|(?:original|previous|against|replac\w+|correct\w+|cancel\w+)\b[^()\d]*\binvoice)\b\.?"
    r"\s*(?:(?:number|num|no|id|ref(?:erence)?)\b\.?)?\s*[:#]*\s*(?=\S*\d)[^()]*$",
    re.IGNORECASE,
)
#: The same words anywhere before a date: it is not the date of this document.
_CORRECTS = re.compile(rf"\b(?:{_CORRECTED}|replac|cancel)", re.IGNORECASE)
#: "Original Invoice Date": the word before the label.
_ORIGINAL = re.compile(r"\b(?:original|previous)\s+(?:invoice\s+)?$", re.IGNORECASE)
#: The number of the document itself. A date further right in that line is its own.
_OWN_NUMBER = re.compile(
    rf"^(?:(?:tax|vat|gst)\s+)?(?:invoice|inv\b|{_CREDIT})\.?\s*(?:(?:number|num|no|id|ref(?:erence)?)\b|[#:]|\S*\d)",
    re.IGNORECASE,
)
#: "Date" on its own, not "Order Date" or "Delivery date". Tried last.
_PLAIN_DATE = re.compile(
    r"(?P<other>\b(?:due|order|ordered|delivery|ship|shipping|shipment|shipped|dispatch|payment|paid|service"
    r"|supply|start|end|expiry|expiration|valid|print|printed|po|purchase|quote|contract|to|until"
    r"|quotation|estimate|offer|proposal|agreement|(?:delivery|dispatch|despatch)\s+note"
    r"|completion|completed|installation|arrival|departure|check-?in|check-?out|event|travel|renewal)\s+)?"
    r"\bdated?\s*[:\-]?\s*",
    re.IGNORECASE,
)
_DUE_DATE = re.compile(
    r"\b(?:due date|payment due(?: date)?|pay(?:able)? by|due(?: by| on)?)\s*[:\-]?\s*",
    re.IGNORECASE,
)

#: Payment terms in the place of a due date.
_TERMS = re.compile(r"\b(?:net|days?|weeks?|months?|eom)\b", re.IGNORECASE)
_DATE_LIKE = re.compile(r"\d[./-]\d{1,2}[./-]\d|\d\W*[a-z]{3,}\W+\d{2,4}\b|^[a-z]{3,}\W+\d{1,2}\W+\d{2,4}\b", re.IGNORECASE)

#: What the name of a company ends with.
_LEGAL = r"(?:ltd|limited|llc|llp|inc|plc|gmbh|corp|corporation|company|pty|pvt)\b"
#: What may follow the word for a party inside its label: "Bill To / Ship To", "Buyer (Bill to)".
_ALSO = (
    r"(?:\s*\([^()]*\)|\s*(?:[/&+]|and\b)\s*(?:(?:ship|deliver|bill|sold|invoice)\w*[\s-]+to|customer|client|buyer"
    r"|consignee|(?:delivery|shipping|billing)\s+address)\b)"
)
#: "Customer Name", "Client Details", "Buyer's Name and Address".
_ASPECT = (
    r"(?:\s+(?:(?:company|business)\s+)?(?:name|details|information|info|address)\b"
    r"(?:\s*(?:[/&]|and\b)\s*(?:address|details|contact)\b)?)"
)
#: The group is the text after the label. After "Bill To" a word such as "Address" is the start
#: of a name ("Address Systems Ltd"), unless a colon or nothing follows it. A line that says just
#: "Customer Details Ltd" is a name.
_CUSTOMER = re.compile(
    r"^\s*(?:(?:(?:ship|deliver)\w*[\s-]+to\s*(?:[/&+]|and\b)\s*)?(?:bill(?:ed)?|invoiced?|sold)[\s-]+to\b"
    rf"{_ALSO}*(?:(?:{_ASPECT}|\s+party\b){_ALSO}*(?=\s*(?::|$)))?"
    rf"|(?:customer|client|buyer)\b(?:['\u2019]s(?={_ASPECT}))?(?!\s*(?:no|number|num|id|ref\w*|code|account|vat|gst\w*"
    r"|tax|po|order|phone|tel|e-?mail|contact|services?|copy|care|support)\b|\s*#|['\u2019]"
    rf"|{_ASPECT}\s+{_LEGAL})"
    rf"{_ALSO}*{_ASPECT}?{_ALSO}*)(?:\s*:)?\s*(.*)$",
    re.IGNORECASE,
)
#: "14 Harbour Lane" after "Customer Address:". "3M Company" is a name.
_STREET = re.compile(r"\d+(?:[-/]\d+)?[A-Ea-e]?[\s,]")
_ADDRESS_LABEL = re.compile(r"^[^:]*\baddress\b\s*(?::|$)", re.IGNORECASE)
#: "Customer and supplier agree", "Customer is responsible for ...": a sentence, not a label.
_PROSE = re.compile(r"^(?:and|or|is|are|has|have|will|must|shall|may|agrees?|of|satisfaction)\b")
_VENDOR = re.compile(
    rf"^\s*(?:from|vendor|seller|supplier|issued by|billed by)(?:['\u2019]s(?={_ASPECT}))?{_ASPECT}?\s*:\s*(.*)$",
    re.IGNORECASE,
)
#: A bare "To: Example Corp". Only used when no other customer label is found.
_PLAIN_TO = re.compile(r"^\s*to\s*:\s*(.*)$", re.IGNORECASE)
_PARTY_LABEL = re.compile(
    r"^(?:(?:ship|deliver|bill|sold|invoice)\w*[\s-]+to\b"
    r"|(?:from|to|vendor|seller|supplier|issued by|billed by|customer|client|buyer|consignee)"
    rf"(?:{_ASPECT}?{_ALSO}*\s*:|{_ALSO}+\s*$))",
    re.IGNORECASE,
)
#: The label of another header field, with or without its value. "Order Number One Ltd" is a name.
_FIELD = re.compile(
    rf"^(?![^\d:]*\b{_LEGAL}\.?$)"
    r"(?:(?:(?:tax\s+)?invoice|inv|credit\s+(?:note|memo)|(?:purchase\s+)?order|p\.?o|customer|client|account"
    r"|vat|gst|tax|our|your)\.?\s*(?:(?:number|num|no|id|date|ref(?:erence)?)\b|#)"
    r"|(?:number|no|date|date of issue|(?:issue|due|delivery|payment)\s+date|(?:payment\s+)?terms|currency|page"
    r"|ref(?:erence)?|phone|tel|e-?mail|(?:amount|total|balance)\s+due)\.?\s*(?:[:#]|$))",
    re.IGNORECASE,
)
#: The heading of a block or a column, which is not a name: "Invoice Details", "Address".
_HEADING = re.compile(
    r"^(?:(?:invoice|order|payment|delivery|shipping|bank|account|contact|company|project|billing|supplier|seller"
    r"|vendor|customer|client|buyer|consignee)\s+)?(?:details|information|info|summary|address|contact|name)$",
    re.IGNORECASE,
)
#: A field that follows a name after a single space, as in the text of some PDFs:
#: "Harbour Ltd Invoice Date: 1 December 2026". The colon is what tells it from a name.
_FIELD_INSIDE = re.compile(
    r"\s+(?:(?:(?:tax\s+)?invoice|inv|credit\s+(?:note|memo)|(?:purchase\s+|your\s+|our\s+)?order|p\.?o|customer|account"
    r"|vat|gst|tax|our|your|due|issue|delivery|payment)\.?\s*(?:number|num|no|id|date|ref(?:erence)?|terms)?\.?\s*#?"
    r"|date|date\s+of\s+issue|terms|currency|page|ref(?:erence)?|phone|tel|e-?mail|(?:amount|total|balance)\s+due"
    r"|(?:ship|deliver|bill|sold)\w*\s+to)\s*:.*$",
    re.IGNORECASE,
)
#: Words before such a field that belong to its label: "Previous balance due: 20.00".
_QUALIFIER = re.compile(
    r"(?:your|our|original|previous|customer|client|buyer|supplier|sales|purchase|credit|new|net|total|tax|vat|the)",
    re.IGNORECASE,
)
#: "Some label: value". Up to three words, so that few names with a colon are caught.
_LABEL_AND_VALUE = re.compile(r"^[^\s:]+(?:\s+[^\s:]+){0,2}\s*:(?:\s|$)")
_ATTENTION = re.compile(r"^(?:attn|attention|c/o)\b\.?\s*:?\s*(.*)$", re.IGNORECASE)
_NAME_LABEL = re.compile(r"^(?:(?:company|business|customer|client|buyer)\s+)?name\s*:\s*(.+)$", re.IGNORECASE)
#: A title with anything after it. A dash, slash or bracket may also belong to a company's name.
_TITLE = re.compile(
    r"^\s*(?:(?:(?:tax|vat|gst|sales|commercial|pro\s?-?forma|final|interim|partial|retail|service|export|customer|monthly"
    r"|annual|recurring|deposit|corrected|corrective|revised|original|duplicate|simplified|standard|electronic"
    rf"|self[\s-]?billing)\s+){{0,3}}(?:invoice|{_CREDIT})"
    r"(?:\s*(?:(?:number|no|num|id)\b|#|\d).*|\s+dated?\b.*\d.*"
    rf"|\s+(?=\S*\d)\S+(?:\s+(?:[(/\-\u2013\u2014]|dated?\b|page\b).*)?|\s*{_COPY}|\s+(?:original|duplicate|copy)"
    r"|(?:\s*[(/]|\s+[\-\u2013\u2014]|\s+for\b)"
    rf"(?!.*\b{_LEGAL}).*"
    r"|\s+(?:summary|statement|details|and\s+receipt))?"
    r"|(?:customer|client|office|file)\s+copy|bill\s+of\s+supply|statement\s+of\s+account"
    r"|page\s+\d+(?:\s*(?:of|/)\s*\d+)?)\s*$",
    re.IGNORECASE,
)
#: How far below its label a name is looked for.
_BLOCK_LINES = 10
#: Columns of a header: a name or address may hold up to two spaces in a row.
_CELL = re.compile(r"\S+(?: {1,2}\S+)*")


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


def _filled(lines: list[str]) -> Iterator[tuple[int, str]]:
    """Yield the lines that are not empty, with their index; an empty one has no label."""
    return ((index, line) for index, line in enumerate(lines) if line)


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
    """Return the document's number.

    On a credit note its own number is tried first, and the number of the
    invoice it corrects ("Original Invoice No: ...") does not count.
    """
    if credit_note:
        number = (
            _search_number(lines, _CREDIT_LABELLED, _CREDIT_LABEL_ALONE)
            or _search_number(lines, _CREDIT_LOOSE, _CREDIT_TITLE_ALONE)
            or _plain_number(lines)
        )
        if number:
            return number
    return _search_number(lines, _NUMBER_LABELLED, _LABEL_ALONE, credit_note) or _search_number(
        lines, _NUMBER_LOOSE, _TITLE_ALONE, credit_note
    )


def _plain_number(lines: list[str]) -> str | None:
    """Return the number after a label such as "Number:" that starts a column above the item table."""
    for line in filter(None, lines[: lines_above_table(lines)]):
        cells = _WIDE_GAP.split(line.strip())
        for column, cell in enumerate(cells):
            if match := _PLAIN_NUMBER.match(cell):
                value = match[1] or (cells[column + 1] if column + 1 < len(cells) else "")
                if number := _number_in(value):
                    return number
    return None


def _search_number(
    lines: list[str], pattern: re.Pattern[str], alone: re.Pattern[str], credit_note: bool = False
) -> str | None:
    """Return the first number that follows ``pattern``, or stands below a cell that is ``alone``.

    With ``credit_note`` a number that is said to be that of another document is left out.
    """
    loose = pattern in (_NUMBER_LOOSE, _CREDIT_LOOSE)
    for line in filter(None, lines):
        for match in pattern.finditer(line):
            if credit_note and _REFERS_TO_NUMBER.search(_last_column(line[: match.start()])):
                continue
            token = match.group(1).rstrip(".-/_")
            is_date = loose and parse_date(token) is not None
            if any(ch.isdigit() for ch in token) and not is_date:
                more = None if loose or not token.isdigit() else _MORE_DIGITS.match(line, match.end())
                return token + more[0] if more else token
    for index, line in _filled(lines):
        for column, cell in enumerate(_WIDE_GAP.split(line.strip())):
            if alone.match(cell) and (number := _number_in(_value_below(lines, index, column))):
                return number
    return None


def _of_other_document(line: str, match: re.Match[str], credit_note: bool) -> bool:
    """Whether the date label ``match`` belongs to an order or another document named in ``line``.

    That document stands before the label: in the same column, or in the next one to the left.
    """
    *before, own = _WIDE_GAP.split(line[: match.start()])
    label = match[0].lower()
    if credit_note and _REFERS.search(own):
        return True
    if label.startswith(("invoice", "date")) and _ORIGINAL.search(own):
        return True
    if not label.startswith(("dated", "issued", "date:", "date ", "date-")) and label != "date":
        return False  # "Invoice Date", "Issue date"
    if label.startswith(("date of", "date issued")):
        return False
    before = [cell for cell in before if cell]
    if not label.startswith(("dated", "issued")):
        # "Invoice No: 7   PO No: 88   Date: ..." is a row about this invoice.
        cells = [*before, own]
        if any(_OWN_NUMBER.match(cell) and ("credit" in cell.lower() or not credit_note) for cell in cells):
            return False
    if own.strip():
        return bool(_OTHER_DOCUMENT.search(own))
    # The number can have a column of its own: "PO No:   88   Date:"
    left = " ".join(before[-2:] if len(before) > 1 and not re.search(r"\d", before[-2]) else before[-1:])
    return bool(_OTHER_DOCUMENT.search(left) or (credit_note and re.search(rf"\b{_CORRECTED}.*\d", left, re.IGNORECASE)))


def _labels(
    line: str, label: re.Pattern[str], credit_note: bool, beside_order: bool = False
) -> Iterator[re.Match[str]]:
    """Yield the places of ``label`` in ``line``, without those that name another document's date.

    With ``beside_order`` a plain "Date:" next to the number of an order counts.
    """
    for match in label.finditer(line):
        if match.groupdict().get("other"):
            continue
        plain = beside_order and re.match(r"date\b", match[0], re.IGNORECASE)
        if _of_other_document(line, match, credit_note) and not (plain and not _CORRECTS.search(line[: match.start()])):
            continue
        yield match


def _find_date(
    lines: list[str],
    label: re.Pattern[str],
    dayfirst: bool,
    credit_note: bool = False,
    beside_order: bool = False,
) -> ParsedDate | None:
    for index, line in _filled(lines):
        for match in _labels(line, label, credit_note, beside_order):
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


def _find_unread_date(lines: list[str], label: re.Pattern[str], credit_note: bool) -> str | None:
    """Return the text after a "... date" label that should be a date but cannot be read as one."""
    for index, line in _filled(lines):
        for match in _labels(line, label, credit_note):
            if "date" not in match[0].lower():
                continue  # "Total due: 120.00"
            value = _first_column(line[match.end() :])
            if not value or (":" not in match[0] and match[0].endswith(("  ", "\t"))):
                below = _value_below(lines, index, len(_WIDE_GAP.split(line[: match.end()].strip())) - 1)
                value = below if _DATE_LIKE.search(below) or _TERMS.search(below) else ""
            if any(ch.isdigit() for ch in value) and not re.search(r"\bdate\b", value, re.IGNORECASE):
                return value
    return None


def _first_column(line: str) -> str:
    """Return the text before a wide gap (the left column of a two-column line)."""
    return re.split(r"\s{3,}|\t", line.strip())[0].strip()


def _last_column(line: str) -> str:
    """Return the text after the last wide gap."""
    return re.split(r"\s{3,}|\t", line)[-1]


def _without_field(text: str) -> str:
    """Return ``text`` without the header field that follows a name in it."""
    match = _FIELD_INSIDE.search(text)
    return text[: match.start()] if match and not _QUALIFIER.fullmatch(text, 0, match.start()) else text


def _cells(line: str) -> list[tuple[int, str]]:
    """Return the columns of a header line, each with its position."""
    return [(match.start(), match[0]) for match in _CELL.finditer(line)]


def _is_name(text: str) -> bool:
    """Whether ``text`` can be a party's name: not a label, a title, a date or a rule."""
    others = (_PARTY_LABEL, _FIELD, _HEADING, _ATTENTION, _TITLE, RULE_LINE)
    return bool(text) and text[-1] != ":" and not any(other.match(text) for other in others) and not is_period(text)


def _cell_below(cells: list[tuple[int, str]], column: int, row: list[tuple[int, str]]) -> str:
    """Return the cell of ``row`` that stands under ``cells[column]``, or ``""``."""
    start = cells[column][0]
    position, text = min(row, key=lambda cell: abs(cell[0] - start))
    if abs(position - start) <= 2:
        return text
    if len(row) == len(cells):
        return row[column][1]
    # An indented name under a label on the left.
    return row[0][1] if column == 0 and (len(cells) == 1 or row[0][0] < cells[1][0] - 2) else ""


def _party_at(lines: list[str], index: int, column: int, value: str) -> str | None:
    """Return the name that belongs to the party label in ``column`` of line ``index``.

    ``value`` is the text after the label in its own column. Without a name
    there, it is in the next column or in the same column of the lines below.
    """
    cells = _cells(lines[index])
    beside = _without_field(cells[column + 1][1]) if column + 1 < len(cells) else ""
    value = _without_field(value)
    if _is_name(value):
        return value
    if not value and _is_name(beside) and not _LABEL_AND_VALUE.match(beside):
        return beside
    if is_period(value) or (is_period(beside) and cells[column][1].lower().startswith(("from", "to"))):
        return None  # "From: 1 November 2026   To: 30 November 2026"
    person = None
    started = False
    for line in lines[index + 1 : index + 1 + _BLOCK_LINES]:
        row = _cells(line)
        if not row and started:
            break  # the block ends
        started = started or bool(row)
        text = _without_field(_cell_below(cells, column, row)) if row else ""
        if _PARTY_LABEL.match(text):
            break
        if match := _NAME_LABEL.match(text):
            return match[1]
        if match := _ATTENTION.match(text):
            person = person or match[1] or None
        elif _is_name(text) and not _LABEL_AND_VALUE.match(text):
            # A street right below the contact person: the person is the customer.
            return person if person and text[0].isdigit() else text
    return person


def _find_party(lines: list[str], label: re.Pattern[str]) -> str | None:
    """Return the first name with ``label``; labels at the start of a line come first."""
    rows = [(index, _cells(line)) for index, line in _filled(lines)]
    for first in (True, False):
        for index, cells in rows:
            for column, (_, cell) in enumerate(cells):
                match = label.match(cell) if first == (column == 0) else None
                # "Customer" without a colon further right is a column of a table.
                if match is None or not (first or ":" in cell or _PARTY_LABEL.match(cell)):
                    continue
                if _PROSE.match(match[1]):
                    continue
                name = _party_at(lines, index, column, match[1].strip())
                if name and _ADDRESS_LABEL.match(cell) and _STREET.match(name):
                    continue
                # "To: be collected" is a note.
                if name and (label is not _PLAIN_TO or name[0].isupper()):
                    return name
    return None


def _find_vendor(lines: list[str]) -> str | None:
    if name := _find_party(lines, _VENDOR):
        return name
    for line in filter(None, lines):
        candidate = _without_field(_first_column(line))
        if not candidate or _TITLE.match(candidate) or RULE_LINE.match(candidate):
            continue
        label = _CUSTOMER.match(candidate)
        if ":" in candidate or not any(ch.isalpha() for ch in candidate) or not _is_name(candidate):
            return None
        return None if label and not label[1] else candidate
    return None


def _find_customer(lines: list[str]) -> str | None:
    return _find_party(lines, _CUSTOMER) or _find_party(lines, _PLAIN_TO)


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

    if any(_CREDIT_TITLE.match(_first_column(line)) for line in filter(None, lines)):
        invoice.document_type = "credit_note"
    credit_note = invoice.document_type == "credit_note"
    invoice.invoice_number = _find_invoice_number(lines, credit_note)
    invoice.vendor = _find_vendor(lines)
    invoice.customer = _find_customer(lines)
    invoice.currency = detect_currency(re.sub(r" {3,}", "  ", text))

    invoice_date = (_CREDIT_DATE, _PLAIN_DATE, _INVOICE_DATE) if credit_note else (_INVOICE_DATE, _PLAIN_DATE)
    for field_name, labels in (("invoice_date", invoice_date), ("due_date", (_DUE_DATE,))):
        parsed, unread = None, None
        for label in labels:
            parsed = _find_date(lines, label, dayfirst, credit_note)
            if parsed is not None:
                break
            unread = unread or _find_unread_date(lines, label, credit_note)
        if parsed is None and not unread and field_name == "invoice_date" and not credit_note:
            # "PO No: 88      Date: ..." is often a row about this invoice. It counts when no other date does.
            parsed = _find_date(lines, _PLAIN_DATE, dayfirst, beside_order=True)
        if unread and _TERMS.search(unread) and not _DATE_LIKE.search(unread):
            invoice.warnings.append(f'{field_name} is not a date but payment terms: "{unread[:60]}"')
        elif unread:
            invoice.warnings.append(f'{field_name} could not be read: "{unread[:60]}" is not a date in a known format')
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
