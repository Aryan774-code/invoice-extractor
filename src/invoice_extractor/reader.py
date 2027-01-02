"""Read invoice documents from disk as plain text."""

from __future__ import annotations

import codecs
from pathlib import Path
from typing import Any

from invoice_extractor.items import lines_above_table

TEXT_SUFFIXES = {".txt", ".text"}
PDF_SUFFIXES = {".pdf"}

#: Default limit on the text of one document, in bytes. Invoices are a few
#: kilobytes; anything far larger is some other kind of file.
DEFAULT_MAX_BYTES = 2_000_000
#: A PDF may be this many times larger on disk than the text limit (fonts, images).
PDF_SIZE_FACTOR = 25

#: Words of a PDF that are further apart than this many times their height stand
#: in different columns. A space between words is about a third of the height.
_COLUMN_GAP = 1.5
#: The last column starts at most this many characters into the line, so that its
#: place survives the limit on wide gaps (``extract.MAX_GAP``).
_LAST_COLUMN = 56


class PdfSupportMissing(RuntimeError):
    """A PDF was given but the optional ``pdfplumber`` dependency is absent."""


class UnsupportedFile(ValueError):
    """The file type is neither plain text nor PDF."""


class UnreadableFile(ValueError):
    """The file could not be opened or is damaged."""


class FileTooLarge(UnreadableFile):
    """The file, or the text inside it, is over the size limit."""


def _megabytes(size: int) -> str:
    return f"{size / 1_000_000:.1f} MB"


def _check_size(size: int, limit: int, what: str) -> None:
    if limit and size > limit:
        shown, allowed = _megabytes(size), _megabytes(limit)
        if shown == allowed or limit < 100_000:  # "0.0 MB; the limit is 0.0 MB" says nothing
            shown, allowed = f"{size:,} bytes", f"{limit:,} bytes"
        raise FileTooLarge(f"{what} is {shown}; the limit is {allowed}")


def read_text_file(path: Path) -> str:
    """Read a text file as UTF-8 (or UTF-16 with a BOM), falling back to Windows-1252."""
    raw = path.read_bytes()
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return raw.decode("utf-16", errors="replace")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def _keep_columns(lines: list[str], words: list[dict[str, Any]]) -> list[str]:
    """Return ``lines`` of a PDF page with wide gaps where the page has them.

    ``words`` are the words of the page with their places, in reading order. A
    page without columns is returned as it is, and so is one whose words do not
    follow the text. Cells that start at the same place on the page start at the
    same place in the lines.
    """
    rows: list[list[tuple[float, str]]] = []
    position = 0
    for line in lines:
        tokens = line.split()
        found = words[position : position + len(tokens)]
        position += len(tokens)
        if [word["text"] for word in found] != tokens:
            return lines
        row: list[tuple[float, str]] = []
        last: dict[str, Any] | None = None
        for word in found:
            height = word["bottom"] - word["top"]
            if last is not None:
                height = min(height, last["bottom"] - last["top"])
            if last is None or word["x0"] - last["x1"] > _COLUMN_GAP * height:
                row.append((word["x0"], word["text"]))
            else:
                row[-1] = (row[-1][0], f"{row[-1][1]} {word['text']}")
            last = word
        rows.append(row)
    if all(len(row) < 2 for row in rows):
        return lines

    # The columns of the page: places where cells start, a few points apart at most.
    starts: list[float] = []
    widths: list[int] = []
    for start, text in sorted(cell for row in rows for cell in row):
        if not starts or start - starts[-1] > 6:
            starts.append(start)
            widths.append(0)
        widths[-1] = max(widths[-1], len(text))
    widest = _LAST_COLUMN // max(1, len(starts) - 1)
    places = [0]
    for width in widths:
        places.append(places[-1] + min(width + 3, widest))

    spaced = []
    for row in rows:
        line = ""
        for start, text in row:
            column = max(index for index, known in enumerate(starts) if known <= start)
            line = line.ljust(max(places[column], len(line) + 3 if line else 0)) + text
        spaced.append(line)
    return spaced


def read_pdf(path: Path) -> str:
    """Extract the text layer of a PDF with ``pdfplumber``.

    Above the item table, where the two parties and the invoice data often stand
    side by side, a wide gap on the page becomes a wide gap in the text. Pages are
    separated by a form feed, which the extractor treats as a page break. Scanned PDFs without a text layer yield no text; no OCR is done.
    """
    try:
        import pdfplumber
    except ImportError as exc:
        raise PdfSupportMissing(
            "PDF support needs pdfplumber; run: pip install pdfplumber"
        ) from exc
    try:
        with pdfplumber.open(str(path)) as pdf:
            pages = [(page.extract_text() or "").split("\n") for page in pdf.pages]
            above = lines_above_table([line for lines in pages for line in lines])
            for index, lines in enumerate(pages):
                if above <= 0:
                    break
                pages[index] = _keep_columns(lines[:above], pdf.pages[index].extract_words()) + lines[above:]
                above -= len(lines)
    except OSError:
        raise
    except Exception as exc:  # pdfplumber and pdfminer raise many unrelated types
        reason = str(exc) or type(exc).__name__
        raise UnreadableFile(f"not a readable PDF: {reason}") from exc
    return "\f".join("\n".join(lines) for lines in pages)


def read_document(path: Path, max_bytes: int = DEFAULT_MAX_BYTES) -> str:
    """Return the text of ``path``, choosing the reader from its suffix.

    Raises :class:`UnreadableFile` when the file cannot be opened or is damaged,
    and its subclass :class:`FileTooLarge` when a text file, or the text of a
    PDF, is larger than ``max_bytes`` (a PDF file itself may be
    ``PDF_SIZE_FACTOR`` times that). ``max_bytes=0`` switches the limit off.
    """
    suffix = path.suffix.lower()
    try:
        if suffix in PDF_SUFFIXES:
            _check_size(path.stat().st_size, max_bytes * PDF_SIZE_FACTOR, "the file")
            text = read_pdf(path)
            _check_size(len(text), max_bytes, "its text")
            return text
        if suffix in TEXT_SUFFIXES:
            _check_size(path.stat().st_size, max_bytes, "the file")
            return read_text_file(path)
    except OSError as exc:
        raise UnreadableFile(f"cannot read file: {exc.strerror or exc}") from exc
    raise UnsupportedFile(f"unsupported file type: {path.name}")


def collect_files(path: Path) -> list[Path]:
    """Return the invoice files for ``path``.

    A file is returned as is. A directory yields its ``.txt``/``.text``/``.pdf``
    files (not recursive), sorted by name.
    """
    if not path.exists():
        raise FileNotFoundError(f"No such file or directory: {path}")
    if path.is_file():
        return [path]
    wanted = TEXT_SUFFIXES | PDF_SUFFIXES
    return sorted(p for p in path.iterdir() if p.is_file() and p.suffix.lower() in wanted)
