"""Shared fixtures. Every test runs offline."""

from __future__ import annotations

import os
import shutil
from datetime import date
from pathlib import Path

import pytest
from hypothesis import settings

# Property tests are repeatable: the same examples on every run and machine,
# and no deadline, so a slow CI runner cannot make them fail.
settings.register_profile("ci", derandomize=True, deadline=None, max_examples=200)
settings.register_profile("quick", derandomize=True, deadline=None, max_examples=25)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "ci"))

SAMPLES = Path(__file__).resolve().parent.parent / "samples" / "invoices"

#: A fixed "today" so the future-date check never depends on the wall clock.
TODAY = date(2026, 12, 28)


#: The samples the batch tests count rows and warnings of.
FIRST_FOUR = (
    "brightleaf-INV-2041.txt",
    "kestrel-cloud-KC-2026-118.txt",
    "marlow-finch-MF-0057.txt",
    "tidewater-TL-88213.txt",
)


@pytest.fixture
def samples_dir() -> Path:
    return SAMPLES


@pytest.fixture
def four_samples(tmp_path: Path) -> Path:
    """A folder holding copies of ``FIRST_FOUR`` only."""
    folder = tmp_path / "four"
    folder.mkdir()
    for name in FIRST_FOUR:
        shutil.copyfile(SAMPLES / name, folder / name)
    return folder


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """With ``INVOICE_EXTRACTOR_NO_SKIPS=1`` a skipped test fails the run.

    CI sets it on the job that installs the PDF extra, so that the PDF tests
    cannot silently stop running.
    """
    if os.environ.get("INVOICE_EXTRACTOR_NO_SKIPS") != "1" or exitstatus != 0:
        return
    reporter = session.config.pluginmanager.get_plugin("terminalreporter")
    skipped = len(reporter.stats.get("skipped", [])) if reporter is not None else 0
    if skipped:
        reporter.write_line(f"ERROR: {skipped} test(s) were skipped and INVOICE_EXTRACTOR_NO_SKIPS=1", red=True)
        session.exitstatus = 1


def build_pdf(lines: list[str] | list[list[str]]) -> bytes:
    """Build a minimal PDF with one Courier text line per entry.

    ``lines`` is the text of one page, or a list of pages. Written by hand so
    the PDF tests need no PDF-writing dependency.
    """

    def escape(text: str) -> str:
        return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    pages: list[list[str]] = [list(page) for page in lines] if lines and isinstance(lines[0], list) else [list(lines)]  # type: ignore[arg-type]
    # Objects: 1 catalog, 2 page tree, 3 font, then a page and its content stream per page.
    kids = " ".join(f"{4 + 2 * index} 0 R" for index in range(len(pages)))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode("latin-1"),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>",
    ]
    for index, page in enumerate(pages):
        body = " ".join(f"({escape(line)}) Tj T*" for line in page)
        stream = f"BT /F1 10 Tf 12 TL 40 800 Td {body} ET".encode("latin-1")
        objects.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents %d 0 R "
            b"/Resources << /Font << /F1 3 0 R >> >> >>" % (5 + 2 * index)
        )
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + obj + b"\nendobj\n"
    xref_at = len(out)
    out += b"xref\n0 %d\n" % (len(objects) + 1)
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\n" % (len(objects) + 1)
    out += b"startxref\n%d\n%%%%EOF\n" % xref_at
    return bytes(out)
