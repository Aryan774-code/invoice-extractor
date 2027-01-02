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
    PAGE_MARK,
    SYMBOL_CLASS,
    NumberStyle,
    ambiguity,
    mark_plain_groups,
    parse_amount,
)
from invoice_extractor.dates import strip_dates
from invoice_extractor.models import LineItem
from invoice_extractor.totals import flatten_pipes, is_totals_line
from invoice_extractor.validate import row_adds_up
from invoice_extractor.withholding import is_withholding_line, names_an_item

RULE_LINE = re.compile(r"^[\s\-=_+|.*:]+$")

_HEADER_ITEM = re.compile(r"\b(?:description|item|service|product|details|particulars)s?\b", re.IGNORECASE)
_HEADER_VALUE = re.compile(r"\b(?:amount|total|price|value)\b", re.IGNORECASE)
_TABLE_END = re.compile(r"^\s*(?:notes?|terms|payment|thank|bank)\b", re.IGNORECASE)
_PAGE_BREAK = re.compile(r"^\(?\s*(?:continued|page\s+\d|carried|brought)\b", re.IGNORECASE)
_WIDE_GAP = re.compile(r"\s{2,}|\t")
_WIDE_RUN = re.compile(r"[ \t]{3,}|\t")
#: How many lines a page footer and the next page's heading may take up between
#: the last row of one page and the repeated table header of the next.
_PAGE_GAP = 12

#: Column roles and the header texts that name them; the first match wins.
_TAX_WORD = r"(?:sales tax|tax|vat|[csi]?gst)"
_COLUMNS = (
    ("code", rf"{_TAX_WORD}\s*code"),
    ("tax_rate", rf"{_TAX_WORD}\s*(?:%|rate)|%\s*{_TAX_WORD}"),
    ("discount_rate", r"disc(?:ount)?\.?\s*(?:%|rate)|%\s*disc(?:ount)?\.?"),
    ("unit", r"(?:unit|item|list)\s*(?:price|cost|rate)|price\s*(?:per unit|/\s*unit|each)|rate|price"),
    ("amount", r"(?:line|net|gross|total|taxable|extended)\s*(?:amount|total|price|value)|amount|total"),
    ("tax", rf"{_TAX_WORD}(?:\s*(?:amount|amt)\.?)?"),
    ("discount", r"disc(?:ount)?\.?(?:\s*(?:amount|amt)\.?)?"),
    ("qty", r"qty\.?|quantity|hours|hrs|units"),
    ("ignored", r"hsn(?:\s*/\s*sac)?(?:\s*code)?|sac(?:\s*code)?"),
    ("sku", r"sku|(?:item|product|part|article|stock)\s*(?:code|no\.?|number|#|id)|code|article"),
    ("position", r"#|no\.?|pos\.?|line|(?:s|sr|sl)\.?\s*no\.?|sr\.?|sl\.?"),
    ("measure", r"unit|uom"),
    ("date", r"(?:service\s+)?date"),
    (
        "desc",
        r"(?:(?:item|product|service)\s+)?(?:descriptions?(?:\s+of\s+(?:goods|services|items|work|supply)"
        r"(?:\s*(?:/|&|and|or)\s*(?:goods|services))?)?|details|particulars)|items?|services?|products?",
    ),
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
#: What stands in a tax column in place of a rate: a code ("T1", "S", "GST") or a word ("Exempt", "No VAT").
_TAX_CODE = (
    r"(?:(?-i:[A-Z]{1,2}\d{0,2}|[A-Z]{3})|\*|n/a|o/s|std\.?|standard(?:\s+rated?)?|reduced(?:\s+rated?)?|zero(?:[\s-]rated?)?"
    r"|exempt|nil|none|yes|no|incl\.?|included|(?:no|non)[\s-]?(?:vat|tax|gst)|(?:non[\s-]?)?taxable"
    r"|(?:outside|out\s+of)\s+(?:the\s+)?scope)"
)
#: The unit behind a quantity ("10 kg") or a price ("2.00/kg", "50.00 per week").
_MEASURE = (
    r"(?:kgs?|g|lbs?|oz|mt|t|ton(?:ne)?s?|qtl|m[23]?|cm|mm|km|ft|yds?|sq\.?\s?(?:m|ft)|sqm|met(?:er|re)s?|l|ltrs?|lit(?:er|re)s?"
    r"|ml|gal|bags?|box(?:es)?|packs?|pkt?s?|pairs?|sets?|rolls?|sheets?|nos?|pcs?|pieces?|ea|each|wks?|weeks?|months?|mths?"
    r"|days?|hrs?|hours?|mins?|years?|yrs?|units?|doz(?:en)?|cases?|cartons?|ctns?|bottles?|nights?|trips?|visits?|users?"
    r"|licen[cs]es?|pages?|words?)\b\.?"
)
_PER_MEASURE = rf"\s?(?:(?:/|per\b|p/)\s?{_MEASURE}|each\b|ea\b\.?)"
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
    "code": rf"(?:{_TAX_CODE}|\d{{1,2}})",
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
    "code": r".*",
}
_VALUE_PATTERN = {role: re.compile(pattern, re.IGNORECASE) for role, pattern in _VALUE.items()}
_CELL_PATTERN = {role: re.compile(pattern, re.IGNORECASE) for role, pattern in _CELL_VALUE.items()}
_TAX_CODE_CELL = re.compile(_TAX_CODE, re.IGNORECASE)
_PRICE_PER_MEASURE = re.compile(rf"(?P<price>{MONEY_PATTERN}){_PER_MEASURE}", re.IGNORECASE)
#: Values with a unit or a code, tried last. A row read with them must add up.
_LOOSE_VALUE = {
    **_VALUE,
    "qty": rf"-?{DIGITS_PATTERN}(?:\s?(?:x|{_MEASURE}))?",
    "unit": rf"{MONEY_PATTERN}(?:{_PER_MEASURE})?",
}
_BLANK_CELL = {"", "-", "\u2013", "\u2014", "n/a", "N/A"}

_FULL_ROW = ("desc", "qty", "unit", "amount")
_FULL_ROW_QTY_FIRST = ("qty", "desc", "unit", "amount")
_AMOUNT_ONLY = re.compile(rf"^(?P<desc>.+?)(?P<gap>\s+)(?P<amount>{MONEY_PATTERN})$", re.IGNORECASE)
_BARE_INTEGER = re.compile(r"\d+")
_ENDS_WITH_CENTS = re.compile(r"[.,]\d{2}\D{0,5}$")
_LEFTOVER_VALUES = re.compile(r"(?:%|\d[.,]\d{2}|(?:^|\s)\d+\s+\d+)$")
#: Numbers that stand apart near the end of a description, with at most a unit or a code after each:
#: "Cement 20 bag 350", "Flour 10 2.00 each". In "Stud 2 x 4" and "Rooms 5 to 10" they belong together.
_APART = rf"-?(?:[A-Z]{{0,3}}{SYMBOL_CLASS})?{DIGITS_PATTERN}"
_LOST_VALUES = re.compile(
    rf"(?:^|\s){_APART}\s+(?:(?!(?:x|to|by|and|or|of)\s)[^\W\d]+\.?\s+)?{_APART}(?:{_PER_MEASURE}|/\d+|\s+\D\S*)?$"
    rf"|(?:^|\s){SYMBOL_CLASS}{DIGITS_PATTERN}(?:{_PER_MEASURE}|\s+{_TAX_CODE})$",
    re.IGNORECASE,
)
_JOINABLE = re.compile(r"(?<![\d.,])(?P<head>\d{1,3}) (?=\d{3}(?!\d))")
#: ``2.000`` or ``12.500``: a point that may group thousands.
_POINT_GROUP = re.compile(r"(?<![\d.,])[1-9]\d{0,2}\.\d{3}(?![\d.,])")
_MAX_JOINS = 6
#: Characters of alternative readings one table may try (rows x readings x
#: length). Beyond it rows are read as written, with a warning; this bounds the
#: time spent on a document full of digits separated by single spaces.
_READING_BUDGET = 300_000


def _row_regex(roles: tuple[str, ...], values: dict[str, str] = _VALUE) -> re.Pattern[str]:
    groups = (f"(?P<c{index}>{values[role]})" for index, role in enumerate(roles))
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


def lines_above_table(lines: list[str]) -> int:
    """Return how many of ``lines`` stand above the item table, or above the totals if there is none."""
    if found := _find_header(lines):
        return found[0]
    return next((index for index, line in enumerate(lines) if is_totals_line(line)), len(lines))


def _readings(row: str, joins: bool = True) -> list[tuple[int, str]]:
    """Return ``row`` with every choice of spaces read as thousands separators.

    The result pairs the number of joined spaces with the text, fewest first.
    Without ``joins`` only the row as written is returned.
    """
    gaps = [match.end("head") for match in _JOINABLE.finditer(row)][-_MAX_JOINS:] if joins else []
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

    def __init__(self, layout: _Layout, style: NumberStyle, has_cents: bool, alternative: bool = True) -> None:
        self.layout = layout
        self.style = style
        self.row_style = style  #: how the numbers of the row read last were understood
        #: The same reader for a document whose points group thousands (``12.500`` is 12500).
        self._grouped = (
            _TableReader(layout, replace(style, decimal_comma=True), has_cents, alternative=False)
            if alternative and not style.decimal_comma
            else None
        )
        self.has_cents = has_cents
        self.warnings: list[str] = []
        self._doubtful: dict[str, None] = {}
        self._budget = _READING_BUDGET
        self._shown = ""  #: the row being read, as written, for warnings
        self._patterns: list[tuple[tuple[str, ...], re.Pattern[str]]] = []
        generic = _FULL_ROW_QTY_FIRST if layout.roles[0] == "qty" else _FULL_ROW
        orders: list[tuple[str, ...]] = [generic]
        if all(layout.roles) and set(layout.roles) != {"desc", "amount"} and "amount" in layout.roles:
            orders.insert(0, layout.roles)
        for roles in dict.fromkeys(orders):
            self._patterns.append((roles, _row_regex(roles)))
        #: The same orders with units and codes. In "Description  VAT  Amount" the code may belong to the description.
        self._loose: list[tuple[tuple[str, ...], re.Pattern[str]]] = []
        for roles, _ in self._patterns:
            after_number = all(
                left in ("qty", "unit", "discount", "discount_rate", "amount", "tax", "tax_rate")
                for left, role in zip(roles, roles[1:], strict=False)
                if role in ("tax", "tax_rate")
            )
            code = {role: rf"(?:{_VALUE[role]}|{_TAX_CODE})" for role in ("tax", "tax_rate") if after_number}
            self._loose.append((roles, _row_regex(roles, {**_LOOSE_VALUE, **code})))
        self._fits_header = False  #: the row has as many cells as the header
        without_desc = tuple(role for role in generic if role != "desc")
        self._numbers_only = (without_desc, _row_regex(without_desc))

    def _number(self, value: str) -> Decimal | None:
        return parse_amount(value, self.style)

    def _readings(self, row: str) -> list[tuple[int, str]]:
        """Return the readings of ``row`` to try, as long as the budget lasts."""
        if self._budget <= 0:
            return _readings(row, joins=False)
        readings = _readings(row)
        if len(readings) > 1:
            self._budget -= len(readings) * len(row)
            if self._budget <= 0:
                self.warnings.append(
                    "the item table has too many numbers separated by single spaces; "
                    "from here on a space is no longer tried as a thousands separator"
                )
        return readings

    def read(self, row: str) -> LineItem | None:
        """Return the item on ``row``, or ``None`` if it has no amount."""
        self._doubtful.clear()
        item = self._read(row)
        self.row_style = self.style
        if item is not None and self._grouped is not None and _POINT_GROUP.search(row) and not row_adds_up(item):
            # "2.000  12.500  25.000.000" only adds up if the points group thousands.
            other = self._grouped.read(row)
            if other is not None and row_adds_up(other):
                self._doubtful.clear()
                self.warnings.extend(self._grouped.warnings)
                item, self.row_style = other, self._grouped.style
            self._grouped.warnings.clear()
            if item is other:
                return item
        if item is not None:
            for value in self._doubtful:
                self.warnings.append(
                    f"item row {_shorten(row)!r}: {value} could be a rate or an amount and was not recorded"
                )
        return item

    def _read(self, row: str) -> LineItem | None:
        cells = _split_cells(row, self.layout.piped)
        self._fits_header = (self.layout.piped or self.layout.aligned) and len(cells) == len(self.layout.roles)
        if self._fits_header:
            item = self._from_values(self.layout.roles, cells, delimited=True)
            if item is not None or self.layout.piped:
                return item
        if self.layout.piped:
            return None
        # Only the order of the values counts from here on, so wide gaps are
        # narrowed; matching a row is quadratic in the length of its gaps.
        self._shown = row
        row = _WIDE_RUN.sub("  ", row)
        return self._from_order(row) or self._from_loose_order(row) or self._amount_only(row)

    def _from_values(
        self, roles: tuple[str, ...], values: list[str], delimited: bool = False
    ) -> LineItem | None:
        """Build an item from one value per column; ``None`` if a value does not fit its column."""
        patterns = _CELL_PATTERN if delimited else _VALUE_PATTERN
        columns: dict[str, list[str]] = {}
        per_measure = False
        for role, value in zip(roles, values, strict=True):
            if role in ("", "ignored", "position", "measure", "code"):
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
                if role in ("tax", "tax_rate") and _TAX_CODE_CELL.fullmatch(value):
                    continue
                value = mark_plain_groups(value) if delimited else value
                if role == "unit" and (match := _PRICE_PER_MEASURE.fullmatch(value)):
                    value, per_measure = match["price"], True
                elif role == "qty" and not delimited:
                    value = re.sub(rf"\s?{_MEASURE}$", "", value, flags=re.IGNORECASE)
                if not patterns[role].fullmatch(value) or self._number(value) is None:
                    return None
            columns.setdefault(role, []).append(value)
        if "amount" not in columns:
            return None

        def first(role: str) -> Decimal | None:
            return self._number(columns[role][0]) if role in columns else None

        item = LineItem(
            description=_plain(" ".join(columns.get("desc", []))),
            amount=self._number(columns["amount"][0]) or Decimal(0),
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
                other = replace(item, amount=self._number(value) or Decimal(0))
                item = other if row_adds_up(other) else item
        # "0.90 / 100 pcs" and "50.00 per week" for 10 days: such a price must explain the amount.
        return None if per_measure and not row_adds_up(item) else item

    def _with_column(self, item: LineItem, name: str, value: str) -> LineItem:
        """Return ``item`` with a tax or discount value, as an amount or as a rate.

        A bare integer ("20" under "VAT") could be either. It is only used if
        one of the two explains the amount of the row.
        """
        number = abs(self._number(value) or Decimal(0)) if name == "discount" else self._number(value) or Decimal(0)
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
        readings = self._readings(row)
        for roles, pattern in self._patterns:
            candidates: list[tuple[int, LineItem]] = []
            for joins, text in readings:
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

    def _from_loose_order(self, row: str) -> LineItem | None:
        """Read a row with a unit behind a number or a code in the tax column, if it adds up."""
        for roles, pattern in self._loose:
            match = pattern.match(row)
            item = self._from_values(roles, list(match.groups())) if match else None
            if item is not None and row_adds_up(item):
                return self._split_code(item) if roles != self.layout.roles else item
        return None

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
                f"item row {_shorten(self._shown)!r} is ambiguous: a space may separate columns or thousands; "
                f"amount read as {chosen.amount}"
            )
        return chosen

    def _amount_only(self, row: str) -> LineItem | None:
        """Fall back to a description followed by an amount."""
        candidates: list[tuple[int, LineItem]] = []
        for joins, text in self._readings(row):
            match = _AMOUNT_ONLY.match(text)
            if not match:
                continue
            bare = _BARE_INTEGER.fullmatch(match["amount"]) is not None
            if bare and self.has_cents and len(match["gap"].expandtabs()) < 2:
                continue  # "Model 4711" below amounts such as 10.00
            amount = self._number(match["amount"])
            if amount is not None:
                candidates.append((joins, LineItem(_plain(match["desc"]), amount)))
        if not candidates:
            return None
        item = self._choose(candidates, row)
        has_values = bool({"qty", "unit"} & set(self.layout.roles))
        lost = has_values and (
            self._fits_header or _LOST_VALUES.search(" ".join(strip_dates(item.description).split())) is not None
        )
        if lost or (len(self.layout.roles) != 2 and _LEFTOVER_VALUES.search(item.description)):
            self.warnings.append(
                f"item row {_shorten(self._shown)!r} does not match the table columns; "
                f"only the description and the amount {item.amount} were read"
            )
        return self._split_code(item)


def _number(value: str, style: NumberStyle | None = None) -> Decimal | None:
    return parse_amount(value, style)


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


def _is_noise(line: str) -> bool:
    stripped = line.strip()
    return not stripped or stripped == PAGE_MARK or RULE_LINE.match(stripped) is not None


def _repeated_header(
    body: list[str], start: int, headers: set[int], last_header: int, reader: _TableReader
) -> int | None:
    """Return the index of the table header repeated on the next page, if ``start`` begins a page footer.

    That is the case when the header comes again (``headers`` lists where)
    within ``_PAGE_GAP`` lines and no line in between is an item row.
    """
    if start >= last_header:
        return None
    seen = 0
    for index in range(start, len(body)):
        if _is_noise(body[index]):
            continue
        stripped = body[index].strip()
        if index in headers:
            return index
        seen += 1
        if seen > _PAGE_GAP:
            return None
        if _PAGE_BREAK.match(stripped) or is_totals_line(flatten_pipes(stripped)):
            continue
        noted = len(reader.warnings)
        is_row = reader.read(stripped) is not None
        del reader.warnings[noted:]
        if is_row:
            return None
    return None


def find_line_items(lines: list[str], style: NumberStyle, warnings: list[str]) -> tuple[list[LineItem], set[int]]:
    """Read the first item table in ``lines``, across page breaks.

    A table that continues on the next page under the same header is read as
    one: the page footer and heading between the last row of a page and the
    repeated header are left out. A line holding ``PAGE_MARK`` is a page break.

    Returns the items and the indexes of the lines that were used up (item
    rows and page furniture), so that an item such as "Delivery van hire" is
    not taken for a shipping line as well, nor a page subtotal for the subtotal.
    """
    found = _find_header(lines)
    if found is None:
        return [], set()
    header_index, layout = found
    body = lines[header_index + 1 :]
    reader = _TableReader(layout, style, has_cents=any(_ENDS_WITH_CENTS.search(line) for line in body))

    ignored = [cell for cell, role in zip(_split_cells(layout.header, layout.piped), layout.roles, strict=False) if not role]
    if ignored and len(layout.roles) > 1:
        names = ", ".join(repr(_plain(name)) for name in ignored)
        warnings.append(f"item table column(s) not recognised and ignored: {names}")

    no_quantities = not {"qty", "unit"} & set(layout.roles)
    entries: list[_Row | _Text] = []
    used: set[int] = set()
    first = header_index + 1
    header_words = layout.header.split()
    headers = {index for index, line in enumerate(body) if line.split() == header_words}
    last_header = max(headers, default=-1)
    position = 0
    after_gap = False  # the previous line was blank, a rule or a page break
    rows = 0
    last_row: _Row | None = None
    while position < len(body):
        line, number = body[position], first + position
        position += 1
        stripped = line.strip()
        if _is_noise(line) or stripped.split() == header_words:
            after_gap = True
            continue
        noted = len(reader.warnings)
        is_break = _PAGE_BREAK.match(stripped) is not None
        item = None if is_break else reader.read(stripped)
        label = flatten_pipes(stripped)
        withheld = is_withholding_line(label) and not (item is not None and no_quantities and names_an_item(label))
        ends = is_totals_line(label) or withheld or _TABLE_END.match(label) is not None
        ends = ends and not _is_item_despite_label(item)
        wrapped = last_row is not None and (stripped[0].islower() or _indent(line) > last_row.indent)
        if ends or is_break or (item is None and (after_gap or not wrapped)):
            resume = _repeated_header(body, position - 1, headers, last_header, reader)
            if resume is not None:  # a page footer: go on below the header of the next page
                del reader.warnings[noted:]
                used.update(range(number, first + resume + 1))
                position = resume + 1
                after_gap = True
                continue
        after_gap = False
        if ends:
            del reader.warnings[noted:]
            break
        if item is not None:
            last_row = _Row(item, number, _indent(line))
            entries.append(last_row)
            rows += 1
            _note_ambiguous_numbers(item, stripped, reader.row_style, rows, reader.warnings)
        else:
            filled = sum(cell not in _BLANK_CELL for cell in _split_cells(stripped, layout.piped))
            broken = filled > (1 if layout.piped else 2)
            text = " ".join(label.split()) if layout.piped and not broken else stripped
            entries.append(_Text(_plain(text), number, _indent(line), broken))

    warnings.extend(reader.warnings)
    items = _attach_text(entries, warnings)
    return items, used | {entry.line for entry in entries if isinstance(entry, _Row)}


def _note_ambiguous_numbers(
    item: LineItem, row: str, style: NumberStyle, number: int, warnings: list[str]
) -> None:
    """Warn about numbers such as ``1.234``, unless the row's arithmetic settles them."""
    tokens = [token for token in re.split(r"[\s|]+", row) if token]
    values = {abs(value) for value in (item.quantity, item.unit_price, item.amount) if value is not None}
    doubtful = [t for t in tokens if ambiguity(t, style) and abs(_number(t, style) or 0) in values]
    amount_is_clear = all(abs(_number(token, style) or 0) != abs(item.amount) for token in doubtful)
    if doubtful and not (amount_is_clear and row_adds_up(item)):
        for token in dict.fromkeys(doubtful):
            warnings.append(f"line {number}: {ambiguity(token, style)}")
