"""Read invoice documents from disk as plain text."""

from __future__ import annotations

import codecs
from pathlib import Path

TEXT_SUFFIXES = {".txt", ".text"}
PDF_SUFFIXES = {".pdf"}


class PdfSupportMissing(RuntimeError):
    """A PDF was given but the optional ``pdfplumber`` dependency is absent."""


class UnsupportedFile(ValueError):
    """The file type is neither plain text nor PDF."""


class UnreadableFile(ValueError):
    """The file could not be opened or is damaged."""


def read_text_file(path: Path) -> str:
    """Read a text file as UTF-8 (or UTF-16 with a BOM), falling back to Windows-1252."""
    raw = path.read_bytes()
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return raw.decode("utf-16", errors="replace")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def read_pdf(path: Path) -> str:
    """Extract the text layer of a PDF with ``pdfplumber``.

    Scanned PDFs without a text layer yield an empty string; no OCR is done.
    """
    try:
        import pdfplumber
    except ImportError as exc:
        raise PdfSupportMissing(
            'PDF support needs pdfplumber; run: pip install "invoice-extractor[pdf]"'
        ) from exc
    try:
        with pdfplumber.open(str(path)) as pdf:
            pages = [page.extract_text() or "" for page in pdf.pages]
    except OSError:
        raise
    except Exception as exc:  # pdfplumber and pdfminer raise many unrelated types
        reason = str(exc) or type(exc).__name__
        raise UnreadableFile(f"not a readable PDF: {reason}") from exc
    return "\n".join(pages)


def read_document(path: Path) -> str:
    """Return the text of ``path``, choosing the reader from its suffix.

    Raises :class:`UnreadableFile` when the file cannot be opened or is damaged.
    """
    suffix = path.suffix.lower()
    try:
        if suffix in PDF_SUFFIXES:
            return read_pdf(path)
        if suffix in TEXT_SUFFIXES:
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
