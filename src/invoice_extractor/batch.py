"""Extract a file or a folder and keep track of what failed.

This is the entry point for other programs::

    from invoice_extractor import extract_path

    result = extract_path("invoices/")
    result.invoices   # what was extracted
    result.failures   # the files that were not, each with a reason
    result.to_dict()  # the JSON that ``invoice-extract --json`` prints

One file that cannot be read never stops the others.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from invoice_extractor.extract import extract_invoice
from invoice_extractor.models import Invoice
from invoice_extractor.reader import (
    DEFAULT_MAX_BYTES,
    PDF_SUFFIXES,
    FileTooLarge,
    PdfSupportMissing,
    UnreadableFile,
    UnsupportedFile,
    collect_files,
    read_document,
)

#: Version of the JSON written by ``--json``. It changes only when a key is
#: removed or renamed or changes its meaning; added keys do not change it.
SCHEMA_VERSION = 1
TOOL_NAME = "invoice-extractor"

#: Values of ``Failure.kind``.
FAILURE_KINDS = ("unreadable", "too_large", "unsupported", "pdf_support_missing", "processing_error")
#: Values of ``BatchResult.status``.
STATUSES = ("ok", "partial", "error")


@dataclass(frozen=True)
class Failure:
    """A file that gave no invoice."""

    source: str  #: file name, as in ``Invoice.source``
    kind: str  #: one of :data:`FAILURE_KINDS`
    reason: str  #: a sentence for a person

    def to_dict(self) -> dict[str, str]:
        return {"source": self.source, "kind": self.kind, "reason": self.reason}

    def __str__(self) -> str:
        return f"{self.source}: skipped ({self.reason})"


@dataclass
class BatchResult:
    """What came out of one file or folder."""

    input: str = ""  #: the path that was given, with forward slashes
    invoices: list[Invoice] = field(default_factory=list)
    failures: list[Failure] = field(default_factory=list)
    error: str | None = None  #: why nothing could be extracted at all, when that is so

    @property
    def with_warnings(self) -> list[Invoice]:
        return [invoice for invoice in self.invoices if invoice.warnings]

    @property
    def status(self) -> str:
        """``ok``: every file gave an invoice. ``partial``: some did. ``error``: none did."""
        if self.error is not None or not self.invoices:
            return "error"
        return "partial" if self.failures else "ok"

    def to_dict(self) -> dict[str, Any]:
        """The JSON object that ``invoice-extract --json`` prints (see ``docs/integration.md``)."""
        from invoice_extractor import __version__

        return {
            "schema_version": SCHEMA_VERSION,
            "tool": TOOL_NAME,
            "tool_version": __version__,
            "status": self.status,
            "input": self.input,
            "summary": {
                "files": len(self.invoices) + len(self.failures),
                "extracted": len(self.invoices),
                "failed": len(self.failures),
                "with_warnings": len(self.with_warnings),
            },
            "invoices": [invoice.to_dict() for invoice in self.invoices],
            "failures": [failure.to_dict() for failure in self.failures],
            "error": self.error,
        }


def _kind(exc: Exception) -> str:
    if isinstance(exc, FileTooLarge):
        return "too_large"
    if isinstance(exc, PdfSupportMissing):
        return "pdf_support_missing"
    if isinstance(exc, UnsupportedFile):
        return "unsupported"
    return "unreadable"


def extract_path(
    path: str | os.PathLike[str],
    *,
    dayfirst: bool = False,
    max_bytes: int = DEFAULT_MAX_BYTES,
    today: date | None = None,
) -> BatchResult:
    """Extract one invoice file, or every invoice file directly inside a folder.

    A file that cannot be read, is larger than ``max_bytes`` or cannot be
    processed is listed in ``failures`` and the others are still extracted.
    When no file gives an invoice, ``error`` says so. Raises
    :class:`FileNotFoundError` if ``path`` does not exist, and :class:`OSError`
    if a folder cannot be listed.
    """
    path = Path(path)
    result = BatchResult(input=path.as_posix())
    for file in collect_files(path):
        try:
            text = read_document(file, max_bytes=max_bytes)
        except (PdfSupportMissing, UnsupportedFile, UnreadableFile) as exc:
            result.failures.append(Failure(file.name, _kind(exc), str(exc)))
            continue
        try:
            invoice = extract_invoice(text, source=file.name, dayfirst=dayfirst, today=today)
        except Exception as exc:  # one odd document must not lose the rest of the batch
            reason = f"could not be processed: {type(exc).__name__}: {exc}"
            result.failures.append(Failure(file.name, "processing_error", reason))
            continue
        if not text.strip():
            hint = "; scanned pages need OCR" if file.suffix.lower() in PDF_SUFFIXES else ""
            invoice.warnings.insert(0, f"the file contains no text{hint}")
        result.invoices.append(invoice)
    if not result.invoices:
        result.error = f"no invoices could be read from {path}"
    return result
