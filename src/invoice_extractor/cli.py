"""Command line interface: ``invoice-extract <file-or-dir> --format json|csv``."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from invoice_extractor import __version__
from invoice_extractor.export import to_csv, to_json
from invoice_extractor.extract import extract_invoice
from invoice_extractor.models import Invoice
from invoice_extractor.reader import (
    PDF_SUFFIXES,
    PdfSupportMissing,
    UnreadableFile,
    UnsupportedFile,
    collect_files,
    read_document,
)


def build_parser() -> argparse.ArgumentParser:
    """Create the argument parser."""
    parser = argparse.ArgumentParser(
        prog="invoice-extract",
        description="Extract structured data from invoice text files (and PDFs) to JSON or CSV.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("path", type=Path, help="an invoice file, or a directory to process in batch")
    parser.add_argument("--format", choices=("json", "csv"), default="json", help="output format")
    parser.add_argument("-o", "--out", type=Path, default=None, help="write to this file instead of stdout")
    parser.add_argument(
        "--dayfirst",
        action="store_true",
        help="read ambiguous dates such as 03/04/2026 as day/month (default: month/day)",
    )
    parser.add_argument(
        "--strict", action="store_true", help="exit with status 1 if any invoice has warnings or any file was skipped"
    )
    parser.add_argument("--quiet", action="store_true", help="do not print warnings to stderr")
    return parser


def process_path(path: Path, dayfirst: bool = False) -> tuple[list[Invoice], list[str]]:
    """Extract every invoice under ``path``.

    Returns the invoices and a list of messages for files that were skipped. A
    file that cannot be read never stops the others from being processed.
    """
    invoices: list[Invoice] = []
    skipped: list[str] = []
    for file in collect_files(path):
        try:
            text = read_document(file)
        except (PdfSupportMissing, UnsupportedFile, UnreadableFile) as exc:
            skipped.append(f"{file.name}: skipped ({exc})")
            continue
        invoice = extract_invoice(text, source=file.name, dayfirst=dayfirst)
        if not text.strip():
            hint = "; scanned pages need OCR" if file.suffix.lower() in PDF_SUFFIXES else ""
            invoice.warnings.insert(0, f"the file contains no text{hint}")
        invoices.append(invoice)
    return invoices, skipped


def _is_input(out: Path, path: Path) -> bool:
    """Whether writing to ``out`` would overwrite one of the invoices under ``path``."""
    return out.exists() and any(out.samefile(file) for file in collect_files(path) if file.exists())


def _fail(message: object) -> int:
    print(f"invoice-extract: error: {message}", file=sys.stderr)
    return 2


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point for the ``invoice-extract`` console script."""
    args = build_parser().parse_args(argv)

    try:
        if args.out is not None and _is_input(args.out, args.path):
            return _fail(f"--out {args.out} is one of the input files and would be overwritten")
        invoices, skipped = process_path(args.path, dayfirst=args.dayfirst)
    except OSError as exc:
        return _fail(exc)
    for message in skipped:
        print(f"invoice-extract: {message}", file=sys.stderr)
    if not invoices:
        return _fail(f"no invoices could be read from {args.path}")

    output = to_json(invoices) if args.format == "json" else to_csv(invoices)
    if args.out is not None:
        try:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(output, encoding="utf-8", newline="\n")
        except OSError as exc:
            return _fail(f"cannot write {args.out}: {exc.strerror or exc}")
    else:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        sys.stdout.write(output)

    with_warnings = [invoice for invoice in invoices if invoice.warnings]
    if not args.quiet:
        for invoice in with_warnings:
            for warning in invoice.warnings:
                print(f"warning: {invoice.source}: {warning}", file=sys.stderr)
        summary = f"{len(invoices)} invoice(s) processed, {len(with_warnings)} with warnings"
        if skipped:
            summary += f", {len(skipped)} file(s) skipped"
        if args.out is not None:
            summary += f", written to {args.out.as_posix()}"
        print(summary, file=sys.stderr)

    return 1 if args.strict and (with_warnings or skipped) else 0
