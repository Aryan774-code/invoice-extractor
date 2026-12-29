"""Command line interface: ``invoice-extract <file-or-dir> --format json|csv``.

With ``--json`` the output is one JSON object for another program to read; its
shape and the exit codes that go with it are in ``docs/integration.md``.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from invoice_extractor import __version__
from invoice_extractor.batch import BatchResult, extract_path
from invoice_extractor.export import to_csv, to_json
from invoice_extractor.models import Invoice
from invoice_extractor.reader import DEFAULT_MAX_BYTES, PDF_SUFFIXES, TEXT_SUFFIXES, collect_files
from invoice_extractor.schema import batch_schema_json, schema_json

#: Exit codes. Without ``--json`` only the first three are used, as in 0.3.0.
EXIT_OK = 0
EXIT_STRICT = 1
EXIT_USAGE = 2
EXIT_PARTIAL = 3
EXIT_INPUT = 4


def build_parser() -> argparse.ArgumentParser:
    """Create the argument parser."""
    parser = argparse.ArgumentParser(
        prog="invoice-extract",
        description="Extract structured data from invoice text files (and PDFs) to JSON or CSV.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "path", type=Path, nargs="?", help="an invoice file, or a directory to process in batch"
    )
    parser.add_argument(
        "--schema",
        action="store_true",
        help="print the JSON Schema of the JSON output and exit (with --json: of the --json object)",
    )
    parser.add_argument("--format", choices=("json", "csv"), default="json", help="output format")
    parser.add_argument(
        "--json",
        action="store_true",
        help="write one JSON object with schema_version, the invoices and the files that failed, for another "
        "program to read; exit status 3 when only some files could be read and 4 when none could",
    )
    parser.add_argument("-o", "--out", type=Path, default=None, help="write to this file instead of stdout")
    parser.add_argument(
        "--dayfirst",
        action="store_true",
        help="read ambiguous dates such as 03/04/2026 as day/month (default: month/day)",
    )
    parser.add_argument(
        "--strict", action="store_true", help="exit with status 1 if any invoice has warnings or any file was skipped"
    )
    parser.add_argument(
        "--max-bytes",
        type=_size,
        default=DEFAULT_MAX_BYTES,
        metavar="N",
        help=f"skip files whose text is larger than N bytes (default: {DEFAULT_MAX_BYTES}; 0 for no limit)",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="do not print warnings or the summary line to stderr (skipped files and errors still are)",
    )
    return parser


def _size(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        value = -1
    if value < 0:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number of bytes (0 or more)")
    return value


def process_path(
    path: Path, dayfirst: bool = False, max_bytes: int = DEFAULT_MAX_BYTES
) -> tuple[list[Invoice], list[str]]:
    """Extract every invoice under ``path``.

    Returns the invoices and a list of messages for files that were skipped. A
    file that cannot be read, is larger than ``max_bytes`` or cannot be
    processed never stops the others from being processed.
    :func:`invoice_extractor.extract_path` returns the same with a reason and
    a kind for every skipped file.
    """
    result = extract_path(path, dayfirst=dayfirst, max_bytes=max_bytes)
    return result.invoices, [str(failure) for failure in result.failures]


def _is_input(out: Path, path: Path) -> bool:
    """Whether writing to ``out`` would overwrite one of the invoices under ``path``."""
    return out.exists() and any(out.samefile(file) for file in collect_files(path) if file.exists())


def _lands_among_inputs(out: Path, path: Path) -> bool:
    """Whether a new file ``out`` would be picked up as an invoice the next time ``path`` is processed."""
    if not path.is_dir() or out.exists() or out.suffix.lower() not in TEXT_SUFFIXES | PDF_SUFFIXES:
        return False
    return out.parent.resolve() == path.resolve()


def _say(message: object) -> None:
    print(f"invoice-extract: error: {message}", file=sys.stderr)


def _write_stdout(text: str) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(text)


def _envelope(result: BatchResult) -> str:
    return json.dumps(result.to_dict(), indent=2) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point for the ``invoice-extract`` console script."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.json and args.format != "json":
        parser.error("--json cannot be combined with --format csv")
    if args.schema:
        sys.stdout.write(batch_schema_json() if args.json else schema_json())
        return EXIT_OK
    if args.path is None:
        parser.error("the following arguments are required: path")

    def fail(message: object, result: BatchResult | None = None) -> int:
        """Nothing was extracted. With --json the reason is also on stdout, as JSON."""
        _say(message)
        if not args.json:
            return EXIT_USAGE
        result = result or BatchResult(input=args.path.as_posix())
        result.error = str(message)
        _write_stdout(_envelope(result))
        return EXIT_INPUT

    try:
        if args.out is not None and _is_input(args.out, args.path):
            return fail(f"--out {args.out} is one of the input files and would be overwritten")
        if args.out is not None and _lands_among_inputs(args.out, args.path):
            return fail(
                f"--out {args.out} is inside the input folder and would be read as an invoice by the next run; "
                "write it somewhere else or give it another suffix"
            )
        result = extract_path(args.path, dayfirst=args.dayfirst, max_bytes=args.max_bytes)
    except OSError as exc:
        return fail(exc)
    invoices = result.invoices
    for failure in result.failures:
        print(f"invoice-extract: {failure}", file=sys.stderr)
    if not invoices:
        return fail(result.error, result)

    if args.json:
        output = _envelope(result)
    else:
        output = to_json(invoices) if args.format == "json" else to_csv(invoices)
    if args.out is not None:
        try:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(output, encoding="utf-8", newline="\n")
        except OSError as exc:
            return fail(f"cannot write {args.out}: {exc.strerror or exc}")
    else:
        _write_stdout(output)

    with_warnings = result.with_warnings
    if not args.quiet:
        for invoice in with_warnings:
            for warning in invoice.warnings:
                print(f"warning: {invoice.source}: {warning}", file=sys.stderr)
        summary = f"{len(invoices)} invoice(s) processed, {len(with_warnings)} with warnings"
        if result.failures:
            summary += f", {len(result.failures)} file(s) skipped"
        if args.out is not None:
            summary += f", written to {args.out.as_posix()}"
        print(summary, file=sys.stderr)

    if args.json and result.failures:
        return EXIT_PARTIAL
    return EXIT_STRICT if args.strict and (with_warnings or result.failures) else EXIT_OK
