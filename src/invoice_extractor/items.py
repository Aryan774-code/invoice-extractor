"""The item table: recognise its columns and read its rows.

A row is read in the most reliable way that applies: by its cells when the
columns are separated by pipes or wide gaps and match the header one to one,
otherwise by the order of the columns in the header. Whatever stays doubtful is
reported in ``warnings``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from decimal import Decimal
from itertools import combinations

from invoice_extractor.amounts import (
    DIGITS_PATTERN,
    GROUP_MARK,
    MONEY_PATTERN,
    NumberStyle,
    ambiguity,
    mark_plain_groups,
    parse_amount,
)
from invoice_extractor.models import LineItem
from invoice_extractor.totals import flatten_pipes, is_totals_line
from invoice_extractor.validate import row_adds_up

RULE_LINE = re.compile(r"^[\s\-=_+|.*:]+$")

_HEADER_ITEM = re.compile(r"\b(?:description|item|service|product|details|particulars)s?\b", re.IGNORECASE)
_HEADER_VALUE = re.compile(r"\b(?:amount|total|price|value)\b", re.IGNORECASE)
_TABLE_END = re.compile(r"^\s*(?:notes?|terms|payment|thank|bank)\b", re.IGNORECASE)
_PAGE_BREAK = re.compile(r"^\(?\s*(?:continued|page\s+\d|carried|brought)\b", re.IGNORECASE)
_WIDE_GAP = re.compile(r"\s{2,}|\t")

#: Column roles and the header texts that name them; the first match wins.
_TAX_WORD = r"(?:sales tax|tax|vat|[csi]?gst)"
_COLUMNS = (
    ("tax_rate", rf"{_TAX_WORD}\s*(?:%|rate)|%\s*{_TAX_WORD}"),
    ("discount_rate", r"disc(?:ount)?\.?\s*(?:%|rate)|%\s*disc(?:ount)?\.?"),
    ("unit", r"(?:unit|item|list)\s*(?:price|cost|rate)|price\s*(?:per unit|/\s*unit|each)|rate|price"),
    ("amount", r"(?:line|net|gross|total|taxable|extended)\s*(?:amount|total|price|value)|amount|total"),
    ("tax", rf"{_TAX_WORD}(?:\s*(?:amount|amt)\.?)?"),
    ("discount", r"disc(?:ount)?\.?(?:\s*(?:amount|amt)\.?)?"),
    ("qty", r"qty\.?|quantity|hours|hrs|units"),
    ("ignored", r"hsn(?:\s*/\s*sac)?(?:\s*code)?|sac(?:\s*code)?"),
    ("sku", r"sku|(?:item|product|part|article|stock)\s*(?:code|no\.?|number|#|id)|code|article"),
    ("position", r"#|no\.?|pos\.?|line|(?:s|sr|sl)\.?\s*no\.?"),
    ("measure", r"unit|uom"),
    ("date", r"(?:service\s+)?date"),
    ("desc", r"(?:(?:item|product|service)\s+)?(?:descriptions?|details|particulars)|items?|services?|products?"),
)
_COLUMN = re.compile("|".join(f"(?P<{role}>{names})" for role, names in _COLUMNS), re.IGNORECASE)
_COLUMN_AT_WORD = re.compile(rf"(?<!\w)(?:{_COLUMN.pattern})(?!\w)", re.IGNORECASE)
_HEADER_NOISE = re.compile(
    r"\([^)]*\)|[\u20ac\u00a3\u20b9$]|\b(?:in\s+)?(?:EUR|USD|GBP|INR|CAD|AUD|CHF)\b"
    r"|\b(?:ex\w*|incl\w*|before|after)\.?\s*(?:tax|vat|gst)\b",
    re.IGNORECASE,
)
_STANDARD = {"desc", "qty", "unit", "amount"}

_QTY = rf"-?{DIGITS_PATTERN}(?:\s?(?:x|hrs?|hours?|pcs?|units?|days?))?"
_PERCENT = rf"{DIGITS_PATTERN}\s?%"
#: How a value of each column looks inside a row whose columns are not marked.
_VALUE = {
    "desc": r".+?",
    "qty": _QTY,
    "unit": MONEY_PATTERN,
    "amount": MONEY_PATTERN,
    "tax": rf"(?:{_PERCENT}|{MONEY_PATTERN})",
    "discount": rf"(?:{_PERCENT}|{MONEY_PATTERN})",
    "tax_rate": rf"{DIGITS_PATTERN}(?:\s?%)?",
    "discount_rate": rf"{DIGITS_PATTERN}(?:\s?%)?",
    "sku": r"(?=\S*\d)\S+",
    "ignored": r"(?=\S*\d)\S+",
    "item": r"\S+",
    "date": r"\d\S*",
    "position": r"\d+[.)]?",
    "measure": r"[A-Za-z]+\.?",
}
#: In a cell of its own a value is delimited, so text columns may hold anything.
_CELL_VALUE = {
    **_VALUE,
    "desc": r".*",
    "qty": rf"-?{DIGITS_PATTERN}(?:\s?[A-Za-z]+\.?)?",
    "sku": r".*",
    "ignored": r".*",
    "item": r".*",
    "date": r".*",
    "position": r".*",
    "measure": r".*",
}
_BLANK_CELL = {"", "-", "\u2013", "\u2014", "n/a", "N/A"}

_FULL_ROW = ("desc", "qty", "unit", "amount")
_FULL_ROW_QTY_FIRST = ("qty", "desc", "unit", "amount")
_AMOUNT_ONLY = re.compile(rf"^(?P<desc>.+?)(?P<gap>\s+)(?P<amount>{MONEY_PATTERN})$", re.IGNORECASE)
_BARE_INTEGER = re.compile(r"\d+")
_ENDS_WITH_CENTS = re.compile(r"[.,]\d{2}\D{0,5}$")
_LEFTOVER_VALUES = re.compile(r"(?:%|\d[.,]\d{2}|(?:^|\s)\d+\s+\d+)$")
_JOINABLE = re.compile(r"(?<![\d.,])(?P<head>\d{1,3}) (?=\d{3}(?!\d))")
_MAX_JOINS = 6


def _row_regex(roles: tuple[str, ...]) -> re.Pattern[str]:
    groups = (f"(?P<c{index}>{_VALUE[role]})" for index, role in enumerate(roles))
    return re.compile(r"^" + r"\s+".join(groups) + r"$", re.IGNORECASE)


@dataclass(frozen=True)
class _Layout:
    """The columns of a table, from its header line. Unrecognised ones have role ``""``."""

    header: str
    roles: tuple[str, ...]
    piped: bool = False
    aligned: bool = False  #: every header column is separated by a wide gap

    @property
    def has_extras(self) -> bool:
        return not set(self.roles) <= _STANDARD


@dataclass
class _Row:
    """A table line with an amount."""

    item: LineItem
    line: int
    indent: int


@dataclass
class _Text:
    """A table line without one: a wrapped description, a heading or something else."""

    text: str
    line: int
    indent: int
    is_broken_row: bool = False  #: has several filled columns, so it is not wrapped text


def _split_cells(line: str, piped: bool) -> list[str]:
    if piped:
        return [cell.strip() for cell in line.strip().removeprefix("|").removesuffix("|").split("|")]
    return _WIDE_GAP.split(line.strip())


def _role(cell: str) -> str:
    match = _COLUMN.fullmatch(" ".join(_HEADER_NOISE.sub(" ", cell).split()))
    return match.lastgroup or "" if match else ""


def _settle_roles(roles: list[str]) -> tuple[str, ...]:
    """Resolve header words that mean different things depending on their neighbours."""
    if roles.count("desc") > 1:  # "Item  Description": the first is a code or a row number
        roles[roles.index("desc")] = "item"
    if "desc" not in roles and "sku" in roles:
        roles[roles.index("sku")] = "desc"
    if "amount" not in roles and roles.count("unit") == 1:  # only "Price"
        roles[roles.index("unit")] = "amount"
    return tuple(roles)


def _read_header(line: str) -> _Layout | None:
    """Return the layout if ``line`` looks like the header of an item table."""
    if not (_HEADER_ITEM.search(line) and _HEADER_VALUE.search(line)) or ":" in line:
        return None
    piped = "|" in line
    cells = _split_cells(line, piped)
    roles = [_role(cell) for cell in cells]
    if piped or (len(cells) > 1 and all(roles)):
        return _Layout(line, _settle_roles(roles), piped, aligned=not piped)

    cleaned = _HEADER_NOISE.sub(" ", line)
    scanned = [match.lastgroup or "" for match in _COLUMN_AT_WORD.finditer(cleaned)]
    if _COLUMN_AT_WORD.sub("", cleaned).strip():
        # Unknown words: keep the cells if there are any, the row order is unreliable.
        known = len(cells) > 2 and roles.count("") < len(cells) - 1
        return _Layout(line, _settle_roles(roles) if known else ("",), aligned=known)
    if "amount" not in scanned and scanned[-1] in ("tax", "discount"):
        scanned.append("amount")  # "... Discount Amount" are two columns, not one
    return _Layout(line, _settle_roles(scanned))


def _find_header(lines: list[str]) -> tuple[int, _Layout] | None:
    """Return the first header line, preferring one made of column names only."""
    found = [(i, layout) for i, line in enumerate(lines) if (layout := _read_header(line)) is not None]
    complete = [(i, layout) for i, layout in found if all(layout.roles) and len(layout.roles) > 1]
    if not found:
        return None
    return (complete or found)[0]


def _readings(row: str) -> list[tuple[int, str]]:
    """Return ``row`` with every choice of spaces read as thousands separators.

    The result pairs the number of joined spaces with the text, fewest first.
    """
    gaps = [match.end("head") for match in _JOINABLE.finditer(row)][-_MAX_JOINS:]
    readings = []
    for count in range(len(gaps) + 1):
        for chosen in combinations(gaps, count):
            chars = list(row)
            for position in chosen:
                chars[position] = GROUP_MARK
            readings.append((count, "".join(chars)))
    return readings


class _TableReader:
    """Reads the rows of one table and collects the warnings about them."""

    def __init__(self, layout: _Layout, style: NumberStyle, has_cents: bool) -> None:
        self.layout = layout
        self.style = style
        self.has_cents = has_cents
        self.warnings: list[str] = []
        self._doubtful: dict[str, None] = {}
        self._patterns: list[tuple[tuple[str, ...], re.Pattern[str]]] = []
        generic = _FULL_ROW_QTY_FIRST if layout.roles[0] == "qty" else _FULL_ROW
        orders: list[tuple[str, ...]] = [generic]
        if all(layout.roles) and set(layout.roles) != {"desc", "amount"} and "amount" in layout.roles:
            orders.insert(0, layout.roles)
        for roles in dict.fromkeys(orders):
            self._patterns.append((roles, _row_regex(roles)))
        without_desc = tuple(role for role in generic if role != "desc")
        self._numbers_only = (without_desc, _row_regex(without_desc))

    def read(self, row: str) -> LineItem | None:
        """Return the item on ``row``, or ``None`` if it has no amount."""
        self._doubtful.clear()
        item = self._read(row)
        if item is not None:
            for value in self._doubtful:
                self.warnings.append(
                    f"item row {_shorten(row)!r}: {value} could be a rate or an amount and was not recorded"
                )
        return item

    def _read(self, row: str) -> LineItem | None:
        cells = _split_cells(row, self.layout.piped)
        if (self.layout.piped or self.layout.aligned) and len(cells) == len(self.layout.roles):
            item = self._from_values(self.layout.roles, cells, delimited=True)
            if item is not None or self.layout.piped:
                return item
        if self.layout.piped:
            return None
        return self._from_order(row) or self._amount_only(row)

    def _from_values(
        self, roles: tuple[str, ...], values: list[str], delimited: bool = False
    ) -> LineItem | None:
        """Build an item from one value per column; ``None`` if a value does not fit its column."""
        patterns = _CELL_VALUE if delimited else _VALUE
        columns: dict[str, list[str]] = {}
        for role, value in zip(roles, values, strict=True):
            if role in ("", "ignored", "position", "measure"):
                continue
            if role == "date":
                role = "desc"  # kept in front of the description
            elif role == "item":
                if not re.search(r"[A-Za-z]", value):
                    continue
                role = "sku"
            elif role not in ("desc", "sku"):
                if value in _BLANK_CELL:
                    continue
                value = mark_plain_groups(value) if delimited else value
                if not re.fullmatch(patterns[role], value, re.IGNORECASE) or _number(value) is None:
                    return None
            columns.setdefault(role, []).append(value)
        if "amount" not in columns:
            return None

        def first(role: str) -> Decimal | None:
            return _number(columns[role][0]) if role in columns else None

        item = LineItem(
            description=_plain(" ".join(columns.get("desc", []))),
            amount=_number(columns["amount"][0]) or Decimal(0),
            quantity=first("qty"),
            unit_price=first("unit"),
            sku=_plain(columns["sku"][0]) or None if "sku" in columns else None,
            discount_rate=first("discount_rate"),
            tax_rate=first("tax_rate"),
        )
        for value in columns.get("discount", []):
            item = self._with_column(item, "discount", value)
        for value in columns.get("tax", []):  # one, or CGST and SGST side by side
            item = self._with_column(item, "tax", value)
        # "Net amount ... Gross amount": take the one that follows from the row.
        for value in columns["amount"][1:]:
            if not row_adds_up(item):
                other = replace(item, amount=_number(value) or Decimal(0))
                item = other if row_adds_up(other) else item
        return item

    def _with_column(self, item: LineItem, name: str, value: str) -> LineItem:
        """Return ``item`` with a tax or discount value, as an amount or as a rate.

        A bare integer ("20" under "VAT") could be either. It is only used if
        one of the two explains the amount of the row.
        """
        number = abs(_number(value) or Decimal(0)) if name == "discount" else _number(value) or Decimal(0)
        rate_name = f"{name}_rate"
        as_amount, as_rate = replace(item), replace(item)
        setattr(as_amount, name, (getattr(item, name) or Decimal(0)) + number)
        setattr(as_rate, rate_name, (getattr(item, rate_name) or Decimal(0)) + number)
        if "%" in value:
            return as_rate
        if number == 0 or not _BARE_INTEGER.fullmatch(value) or row_adds_up(as_amount) > row_adds_up(item):
            return as_amount
        if row_adds_up(as_rate) > row_adds_up(item):
            return as_rate
        self._doubtful[f"{name} value {_plain(value)!r}"] = None
        return item

    def _from_order(self, row: str) -> LineItem | None:
        """Read a row whose columns are only known by their order."""
        for roles, pattern in self._patterns:
            candidates: list[tuple[int, LineItem]] = []
            for joins, text in _readings(row):
                match = pattern.match(text)
                item = self._from_values(roles, list(match.groups())) if match else None
                if item is not None and all(item != known for _, known in candidates):
                    candidates.append((joins, item))
            if roles != self.layout.roles and self.layout.has_extras:
                # Some column is empty or unknown: only trust the row if it adds up.
                candidates = [(joins, item) for joins, item in candidates if row_adds_up(item)]
                candidates = [(joins, self._split_code(item)) for joins, item in candidates]
            if candidates:
                return self._choose(candidates, row)
        return self._without_description(row)

    def _without_description(self, row: str) -> LineItem | None:
        roles, pattern = self._numbers_only
        match = pattern.match(row)
        item = self._from_values(roles, list(match.groups())) if match else None
        return item if item is not None and row_adds_up(item) else None

    def _split_code(self, item: LineItem) -> LineItem:
        """Move the leading code or row number of a description to where it belongs."""
        code, _, rest = item.description.partition(" ")
        role = self.layout.roles[0]
        if rest and role in ("sku", "position") and re.fullmatch(_VALUE[role], code):
            item.description = rest.strip()
            item.sku = code if role == "sku" else item.sku
        return item

    def _choose(self, candidates: list[tuple[int, LineItem]], row: str) -> LineItem:
        """Pick between readings that differ in which spaces group thousands."""
        if len(candidates) == 1:
            return candidates[0][1]
        consistent = [candidate for candidate in candidates if row_adds_up(candidate[1])]
        if len(consistent) == 1:
            return consistent[0][1]
        joined = self.style.space_groups or (bool(consistent) and not self.style.mark_groups)
        chosen = (consistent or candidates)[-1 if joined else 0][1]
        certain = self.style.mark_groups or (self.style.space_groups and consistent)
        if not certain:
            self.warnings.append(
                f"item row {_shorten(row)!r} is ambiguous: a space may separate columns or thousands; "
                f"amount read as {chosen.amount}"
            )
        return chosen

    def _amount_only(self, row: str) -> LineItem | None:
        """Fall back to a description followed by an amount."""
        candidates: list[tuple[int, LineItem]] = []
        for joins, text in _readings(row):
            match = _AMOUNT_ONLY.match(text)
            if not match:
                continue
            bare = _BARE_INTEGER.fullmatch(match["amount"]) is not None
            if bare and self.has_cents and len(match["gap"].expandtabs()) < 2:
                continue  # "Model 4711" below amounts such as 10.00
            amount = _number(match["amount"])
            if amount is not None:
                candidates.append((joins, LineItem(_plain(match["desc"]), amount)))
        if not candidates:
            return None
        item = self._choose(candidates, row)
        if len(self.layout.roles) != 2 and _LEFTOVER_VALUES.search(item.description):
            self.warnings.append(
                f"item row {_shorten(row)!r} does not match the table columns; "
                f"only the description and the amount {item.amount} were read"
            )
        return self._split_code(item)


def _number(value: str) -> Decimal | None:
    return parse_amount(value)


def _plain(text: str) -> str:
    return text.replace(GROUP_MARK, " ").strip()


def _shorten(row: str) -> str:
    return _plain(row)[:60]


def _indent(line: str) -> int:
    expanded = line.expandtabs()
    return len(expanded) - len(expanded.lstrip())


def _is_item_despite_label(item: LineItem | None) -> bool:
    """Whether a row is an item even though it starts like a totals line.

    "Delivery van hire  2  50.00  100.00" is one: it has a quantity and a unit
    price that explain its amount.
    """
    return item is not None and bool(item.description) and row_adds_up(item)


def _attach_text(entries: list[_Row | _Text], warnings: list[str]) -> list[LineItem]:
    """Join wrapped description lines to their rows and return the items in order."""
    items: list[LineItem] = []
    index = 0
    previous: _Row | None = None
    while index < len(entries):
        entry = entries[index]
        if isinstance(entry, _Row):
            if not entry.item.description:
                warnings.append(f"item row with the amount {entry.item.amount} has no description")
            items.append(entry.item)
            previous = entry
            index += 1
            continue

        end = index
        while end < len(entries) and isinstance(entries[end], _Text):
            end += 1
        run = [text for text in entries[index:end] if isinstance(text, _Text)]
        following = entries[end] if end < len(entries) else None

        lead: list[_Text] = []
        if isinstance(following, _Row):
            expected = following.line - 1
            while run and run[-1].line == expected and _leads_into(run[-1], previous, following):
                lead.insert(0, run.pop())
                expected -= 1
        last_line = previous.line if previous else -1
        for text in run:
            follows_row = previous is not None and text.line == last_line + 1
            if previous is None or not follows_row or not _can_be_wrapped(text):
                warnings.append(f"could not parse item row: {text.text[:60]!r}")
                continue
            last_line = text.line
            previous.item.description = _join(previous.item.description, text.text)
            if text.indent <= previous.indent and not text.text[0].islower():
                warnings.append(
                    f"line {len(items)}: {text.text[:60]!r} was read as a continuation of the description"
                )
        if lead and isinstance(following, _Row):
            if len(lead) > 1 and previous is not None and lead[0].line == previous.line + 1:
                warnings.append(
                    f"line {len(items) + 1}: {lead[0].text[:60]!r} was read as the start of the description, "
                    f"but could belong to line {len(items)}"
                )
            wrapped = " ".join(text.text for text in lead)
            following.item.description = _join(wrapped, following.item.description)
        index = end
    return items


def _can_be_wrapped(text: _Text) -> bool:
    return not text.is_broken_row and not _PAGE_BREAK.match(text.text)


def _leads_into(text: _Text, previous: _Row | None, following: _Row) -> bool:
    """Whether ``text`` is the start of the description that ``following`` ends."""
    if not _can_be_wrapped(text):
        return False
    if not following.item.description:
        return True
    hangs_below_previous = previous is not None and text.indent > previous.indent
    return following.indent > text.indent and not hangs_below_previous


def _join(first: str, second: str) -> str:
    return f"{first} {second}".strip()


def find_line_items(lines: list[str], style: NumberStyle, warnings: list[str]) -> tuple[list[LineItem], set[int]]:
    """Read the first item table in ``lines``.

    Returns the items and the indexes of the lines they came from, so that an
    item such as "Delivery van hire" is not taken for a shipping line as well.
    """
    found = _find_header(lines)
    if found is None:
        return [], set()
    header_index, layout = found
    body = lines[header_index + 1 :]
    reader = _TableReader(layout, style, has_cents=any(_ENDS_WITH_CENTS.search(line) for line in body))

    ignored = [cell for cell, role in zip(_split_cells(layout.header, layout.piped), layout.roles) if not role]
    if ignored and len(layout.roles) > 1:
        names = ", ".join(repr(_plain(name)) for name in ignored)
        warnings.append(f"item table column(s) not recognised and ignored: {names}")

    entries: list[_Row | _Text] = []
    for number, line in enumerate(body, start=header_index + 1):
        stripped = line.strip()
        if not stripped or RULE_LINE.match(stripped) or stripped.split() == layout.header.split():
            continue
        noted = len(reader.warnings)
        rows = sum(isinstance(entry, _Row) for entry in entries)
        item = reader.read(stripped)
        label = flatten_pipes(stripped)
        if (is_totals_line(label) or _TABLE_END.match(label)) and not _is_item_despite_label(item):
            del reader.warnings[noted:]
            break
        if item is not None:
            entries.append(_Row(item, number, _indent(line)))
            _note_ambiguous_numbers(item, stripped, style, rows + 1, reader.warnings)
        else:
            filled = sum(cell not in _BLANK_CELL for cell in _split_cells(stripped, layout.piped))
            broken = filled > (1 if layout.piped else 2)
            text = " ".join(label.split()) if layout.piped and not broken else stripped
            entries.append(_Text(_plain(text), number, _indent(line), broken))

    warnings.extend(reader.warnings)
    items = _attach_text(entries, warnings)
    return items, {entry.line for entry in entries if isinstance(entry, _Row)}


def _note_ambiguous_numbers(
    item: LineItem, row: str, style: NumberStyle, number: int, warnings: list[str]
) -> None:
    """Warn about numbers such as ``1.234``, unless the row's arithmetic settles them."""
    tokens = [token for token in re.split(r"[\s|]+", row) if token]
    values = {abs(value) for value in (item.quantity, item.unit_price, item.amount) if value is not None}
    doubtful = [t for t in tokens if ambiguity(t, style) and abs(_number(t) or 0) in values]
    amount_is_clear = all(abs(_number(token) or 0) != abs(item.amount) for token in doubtful)
    if doubtful and not (amount_is_clear and row_adds_up(item)):
        for token in dict.fromkeys(doubtful):
            warnings.append(f"line {number}: {ambiguity(token, style)}")
