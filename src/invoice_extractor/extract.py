"""Field extraction: turn the text of one invoice into an :class:`Invoice`.

Everything here is regular expressions and layout heuristics. There is no
machine learning and no network access; the trade-off is that unusual layouts
are missed, which the validation step reports as warnings.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

from invoice_extractor.amounts import MONEY_PATTERN, NUMBER_TOKEN, detect_currency, parse_amount
from invoice_extractor.dates import ParsedDate, parse_date
from invoice_extractor.models import Invoice, LineItem
from invoice_extractor.validate import validate_invoice

_TOKEN = r"([A-Z0-9][A-Z0-9\-/_.]*)"
_NUMBER_LABELLED = re.compile(
    rf"\b(?:invoice|inv)\.?\s*(?:number|num\.?|no\.?|#|id)\s*[:#]?\s*{_TOKEN}", re.IGNORECASE
)
_NUMBER_LOOSE = re.compile(rf"\binvoice\s*[:#]?\s*{_TOKEN}", re.IGNORECASE)

_INVOICE_DATE = re.compile(
    r"(?<!due )\b(?:invoice date|issue date|date of issue|date issued|issued(?: on)?|date)\s*[:\-]?\s*",
    re.IGNORECASE,
)
_DUE_DATE = re.compile(
    r"\b(?:due date|payment due(?: date)?|pay(?:able)? by|due(?: by| on)?)\s*[:\-]?\s*",
    re.IGNORECASE,
)

_VENDOR = re.compile(r"^\s*(?:from|vendor|seller|supplier|issued by|billed by)\s*:\s*(.+)$", re.IGNORECASE)
_CUSTOMER = re.compile(
    r"^\s*(?:bill(?:ed)? to|invoice to|sold to|customer|client)\s*:?\s*(.*)$", re.IGNORECASE
)
_TITLE = re.compile(r"^\s*(?:tax\s+)?invoice\s*$", re.IGNORECASE)

_TAX_ID = r"(?!\s*(?:id|no\.?|number|num|reg\w*|#)\b)"
_SUBTOTAL = re.compile(r"^\s*(?:sub[\s-]?total|net(?: amount| total)?)\b", re.IGNORECASE)
_TAX = re.compile(rf"^\s*(?:sales tax|tax|vat|gst){_TAX_ID}\b", re.IGNORECASE)
_SHIPPING = re.compile(r"^\s*(?:shipping|delivery|freight|postage)\b", re.IGNORECASE)
_DISCOUNT = re.compile(r"^\s*discount\b", re.IGNORECASE)
_TOTAL_LABELS = (
    re.compile(r"^\s*(?:grand total|invoice total|total amount)\b", re.IGNORECASE),
    re.compile(r"^\s*total(?! due)\b", re.IGNORECASE),
    re.compile(r"^\s*(?:total due|amount due|balance due)\b", re.IGNORECASE),
)
_PERCENT = re.compile(r"(\d+(?:[.,]\d+)?)\s*%")

_HEADER_ITEM = re.compile(r"\b(?:description|item|service|product|details|particulars)\b", re.IGNORECASE)
_HEADER_VALUE = re.compile(r"\b(?:amount|total|price)\b", re.IGNORECASE)
_HEADER_QTY_FIRST = re.compile(r"^\s*(?:qty|quantity)\b", re.IGNORECASE)
_TABLE_END = re.compile(r"^\s*(?:notes?|terms|payment|thank|bank)\b", re.IGNORECASE)
_RULE_LINE = re.compile(r"^[\s\-=_+|.*]+$")

_QTY = r"\d+(?:[.,]\d+)?(?:\s?(?:x|hrs?|hours?|pcs?|units?|days?))?"
_ROW_FULL = re.compile(
    rf"^(?P<desc>.+?)\s+(?P<qty>{_QTY})\s+(?P<unit>{MONEY_PATTERN})\s+(?P<amount>{MONEY_PATTERN})$",
    re.IGNORECASE,
)
_ROW_QTY_FIRST = re.compile(
    rf"^(?P<qty>{_QTY})\s+(?P<desc>.+?)\s+(?P<unit>{MONEY_PATTERN})\s+(?P<amount>{MONEY_PATTERN})$",
    re.IGNORECASE,
)
_ROW_AMOUNT_ONLY = re.compile(rf"^(?P<desc>.+?)\s+(?P<amount>{MONEY_PATTERN})$")


def _find_invoice_number(text: str) -> str | None:
    for pattern in (_NUMBER_LABELLED, _NUMBER_LOOSE):
        for match in pattern.finditer(text):
            token = match.group(1).rstrip(".-/_")
            if any(ch.isdigit() for ch in token):
                return token
    return None


def _find_date(lines: list[str], label: re.Pattern[str], dayfirst: bool) -> ParsedDate | None:
    for line in lines:
        for match in label.finditer(line):
            parsed = parse_date(line[match.end() :], dayfirst=dayfirst)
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
        if not candidate or _TITLE.match(candidate) or _RULE_LINE.match(candidate):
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
        if value:
            return value
        for following in lines[index + 1 :]:
            if following.strip():
                return _first_column(following)
        return None
    return None


def _last_amount(line: str) -> Decimal | None:
    """Return the right-most number on a totals line, ignoring percentages."""
    tokens = NUMBER_TOKEN.findall(_PERCENT.sub(" ", line))
    return parse_amount(tokens[-1]) if tokens else None


def _is_totals_line(line: str) -> bool:
    patterns = (_SUBTOTAL, _TAX, _SHIPPING, _DISCOUNT, *_TOTAL_LABELS)
    return any(pattern.match(line) for pattern in patterns)


def _find_totals(lines: list[str], invoice: Invoice) -> None:
    totals: dict[int, Decimal] = {}
    for line in lines:
        amount = _last_amount(line)
        if amount is None:
            continue
        if _SUBTOTAL.match(line):
            if invoice.subtotal is None:
                invoice.subtotal = amount
        elif _TAX.match(line):
            if invoice.tax is None:
                invoice.tax = amount
                if rate := _PERCENT.search(line):
                    invoice.tax_rate = parse_amount(rate.group(1))
        elif _SHIPPING.match(line):
            if invoice.shipping is None:
                invoice.shipping = amount
        elif _DISCOUNT.match(line):
            if invoice.discount is None:
                invoice.discount = abs(amount)
        else:
            for rank, pattern in enumerate(_TOTAL_LABELS):
                if pattern.match(line):
                    totals.setdefault(rank, amount)
                    break
    if totals:
        invoice.total = totals[min(totals)]


def _find_line_items(lines: list[str], warnings: list[str]) -> list[LineItem]:
    header_index = next(
        (
            i
            for i, line in enumerate(lines)
            if _HEADER_ITEM.search(line) and _HEADER_VALUE.search(line) and ":" not in line
        ),
        None,
    )
    if header_index is None:
        return []

    row_pattern = _ROW_QTY_FIRST if _HEADER_QTY_FIRST.match(lines[header_index]) else _ROW_FULL
    items: list[LineItem] = []
    for line in lines[header_index + 1 :]:
        stripped = line.strip()
        if not stripped or _RULE_LINE.match(stripped):
            continue
        if _is_totals_line(stripped) or _TABLE_END.match(stripped):
            break

        match = row_pattern.match(stripped)
        if match:
            amount = parse_amount(match["amount"])
            if amount is not None:
                items.append(
                    LineItem(
                        description=match["desc"].strip(),
                        quantity=parse_amount(match["qty"]),
                        unit_price=parse_amount(match["unit"]),
                        amount=amount,
                    )
                )
                continue
        match = _ROW_AMOUNT_ONLY.match(stripped)
        amount = parse_amount(match["amount"]) if match else None
        if match and amount is not None:
            items.append(LineItem(description=match["desc"].strip(), amount=amount))
        else:
            warnings.append(f"could not parse item row: {stripped[:60]!r}")
    return items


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
    lines = [line.rstrip() for line in text.replace("\r\n", "\n").split("\n")]
    invoice = Invoice(source=source)

    invoice.invoice_number = _find_invoice_number(text)
    invoice.vendor = _find_vendor(lines)
    invoice.customer = _find_customer(lines)
    invoice.currency = detect_currency(text)

    for field_name, label in (("invoice_date", _INVOICE_DATE), ("due_date", _DUE_DATE)):
        parsed = _find_date(lines, label, dayfirst)
        if parsed is None:
            continue
        setattr(invoice, field_name, parsed.value)
        if parsed.ambiguous:
            order = "day/month" if dayfirst else "month/day"
            invoice.warnings.append(
                f"{field_name} is ambiguous; read as {parsed.value.isoformat()} ({order} order)"
            )

    invoice.line_items = _find_line_items(lines, invoice.warnings)
    _find_totals(lines, invoice)
    invoice.warnings.extend(validate_invoice(invoice, today=today))
    return invoice
