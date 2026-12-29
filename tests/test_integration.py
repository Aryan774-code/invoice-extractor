"""The contract for other programs: ``--json``, its exit codes, and ``extract_path``.

``docs/integration.md`` describes it; these tests hold the page and the code together.
"""

from __future__ import annotations

import contextlib
import io
import json
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

import invoice_extractor
from invoice_extractor import SCHEMA_VERSION, BatchResult, Failure, __version__, extract_path
from invoice_extractor.cli import EXIT_INPUT, EXIT_OK, EXIT_PARTIAL, EXIT_STRICT, EXIT_USAGE, main
from invoice_extractor.schema import batch_schema, batch_schema_json

from .conftest import TODAY
from .test_accuracy_schema import _check

ROOT = Path(__file__).resolve().parent.parent
PAGE = (ROOT / "docs" / "integration.md").read_text(encoding="utf-8")
GOOD = "Acme Ltd\nInvoice No: 1\nDate: 2026-12-01\nDescription  Amount\nWidget  $10.00\nTotal  $10.00\n"
#: Adds up wrongly, so it carries a warning.
DOUBTFUL = GOOD.replace("Total  $10.00", "Total  $12.00")
TOP_KEYS = ["schema_version", "tool", "tool_version", "status", "input", "summary", "invoices", "failures", "error"]


def _valid(data: Any) -> dict[str, Any]:
    schema = batch_schema()
    _check(data, schema, schema)
    assert list(data) == TOP_KEYS
    summary = data["summary"]
    assert summary["extracted"] == len(data["invoices"]) and summary["failed"] == len(data["failures"])
    assert summary["files"] == summary["extracted"] + summary["failed"]
    assert summary["with_warnings"] == sum(bool(invoice["warnings"]) for invoice in data["invoices"])
    assert (data["error"] is not None) == (data["status"] == "error")
    return data  # type: ignore[no-any-return]


@pytest.fixture
def inbox(tmp_path: Path) -> Path:
    """A folder with one clean invoice, one with a warning and one file that cannot be read."""
    folder = tmp_path / "inbox"
    folder.mkdir()
    # Bytes, so that the sizes in the messages are the same on Windows.
    (folder / "a-good.txt").write_bytes(GOOD.encode())
    (folder / "b-doubtful.txt").write_bytes(DOUBTFUL.encode())
    (folder / "c-huge.txt").write_bytes((GOOD + " " * 5000).encode())
    return folder


def _run(args: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    capsys.readouterr()
    code = main(args)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


# --- one unreadable file does not stop the rest -----------------------------------------


def test_folder_with_a_failing_file_gives_the_rest_and_lists_the_failure(
    inbox: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, err = _run([str(inbox), "--json", "--max-bytes", "2000"], capsys)
    data = _valid(json.loads(out))
    assert code == EXIT_PARTIAL == 3
    assert data["status"] == "partial" and data["error"] is None
    assert data["schema_version"] == SCHEMA_VERSION == 1
    assert data["tool"] == "invoice-extractor" and data["tool_version"] == __version__
    assert data["input"] == inbox.as_posix()
    assert [invoice["source"] for invoice in data["invoices"]] == ["a-good.txt", "b-doubtful.txt"]
    assert data["summary"] == {"files": 3, "extracted": 2, "failed": 1, "with_warnings": 1}
    assert data["failures"] == [
        {"source": "c-huge.txt", "kind": "too_large", "reason": "the file is 5,089 bytes; the limit is 2,000 bytes"}
    ]
    assert data["invoices"][0]["total"] == 10.0 and data["invoices"][0]["warnings"] == []
    assert any("totals do not add up" in warning for warning in data["invoices"][1]["warnings"])
    assert "invoice-extract: c-huge.txt: skipped (the file is" in err
    assert "2 invoice(s) processed, 1 with warnings, 1 file(s) skipped" in err


def test_every_kind_of_failure_is_reported_with_its_kind(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import invoice_extractor.batch as batch
    from invoice_extractor.reader import PdfSupportMissing

    real_read, real_extract = batch.read_document, batch.extract_invoice

    def read(path: Path, max_bytes: int = 0) -> str:
        if path.name == "needs-extra.pdf":
            raise PdfSupportMissing("PDF support needs pdfplumber; run: pip install pdfplumber")
        return real_read(path, max_bytes=max_bytes)

    def extract(text: str, **kwargs: Any) -> Any:
        if "boom" in text:
            raise ArithmeticError("boom")
        return real_extract(text, **kwargs)

    monkeypatch.setattr(batch, "read_document", read)
    monkeypatch.setattr(batch, "extract_invoice", extract)
    (tmp_path / "boom.txt").write_text("boom", encoding="utf-8")
    (tmp_path / "damaged.txt").mkdir()  # opening a directory fails on every platform
    (tmp_path / "good.txt").write_text(GOOD, encoding="utf-8")
    (tmp_path / "needs-extra.pdf").write_bytes(b"%PDF-1.4")
    monkeypatch.setattr(batch, "collect_files", lambda path: sorted(tmp_path.iterdir()))

    result = extract_path(tmp_path, max_bytes=0, today=TODAY)  # too_large is tested above
    assert [(failure.source, failure.kind) for failure in result.failures] == [
        ("boom.txt", "processing_error"),
        ("damaged.txt", "unreadable"),
        ("needs-extra.pdf", "pdf_support_missing"),
    ]
    assert [invoice.source for invoice in result.invoices] == ["good.txt"]
    assert result.status == "partial"
    assert all(failure.reason for failure in result.failures)
    assert str(result.failures[0]) == "boom.txt: skipped (could not be processed: ArithmeticError: boom)"
    _valid(result.to_dict())


def test_a_single_file_of_another_type_is_an_unsupported_failure(tmp_path: Path) -> None:
    single = extract_path(_file(tmp_path, "notes.md", "x"))
    assert [(failure.kind, failure.source) for failure in single.failures] == [("unsupported", "notes.md")]
    assert single.status == "error" and single.error is not None
    _valid(single.to_dict())


def _file(folder: Path, name: str, text: str) -> Path:
    path = folder / name
    path.write_bytes(text.encode("utf-8"))
    return path


# --- exit codes ---------------------------------------------------------------------


def test_exit_codes_with_json(inbox: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    good, doubtful = str(inbox / "a-good.txt"), str(inbox / "b-doubtful.txt")

    code, out, _ = _run([good, "--json"], capsys)
    assert code == EXIT_OK == 0 and _valid(json.loads(out))["status"] == "ok"

    code, out, _ = _run([doubtful, "--json"], capsys)  # warnings alone are still a success
    assert code == 0 and _valid(json.loads(out))["status"] == "ok"
    code, out, _ = _run([doubtful, "--json", "--strict"], capsys)
    assert code == EXIT_STRICT == 1 and _valid(json.loads(out))["status"] == "ok"
    assert _run([good, "--json", "--strict"], capsys)[0] == 0

    for strict in ([], ["--strict"]):  # a partial result is 3 with and without --strict
        code, out, _ = _run([str(inbox), "--json", "--max-bytes", "2000", *strict], capsys)
        assert code == 3 and _valid(json.loads(out))["status"] == "partial"

    missing = tmp_path / "nowhere"
    code, out, err = _run([str(missing), "--json"], capsys)
    data = _valid(json.loads(out))
    assert code == EXIT_INPUT == 4
    assert data["status"] == "error" and data["error"].startswith("No such file or directory")
    assert data["input"] == missing.as_posix() and data["invoices"] == [] and data["failures"] == []
    assert "invoice-extract: error: No such file or directory" in err

    code, out, _ = _run([str(inbox), "--json", "--max-bytes", "5"], capsys)  # every file fails
    data = _valid(json.loads(out))
    assert code == 4 and data["status"] == "error" and len(data["failures"]) == 3
    assert data["error"].startswith("no invoices could be read from")

    empty = tmp_path / "empty"
    empty.mkdir()
    code, out, _ = _run([str(empty), "--json"], capsys)
    assert code == 4 and _valid(json.loads(out))["summary"]["files"] == 0


@pytest.mark.parametrize(
    "args",
    [["--json"], ["x.txt", "--json", "--format", "csv"], ["x.txt", "--json", "--max-bytes", "-1"], ["--json", "--nope"]],
)
def test_bad_usage_is_2_and_prints_no_json(args: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as raised:
        main(args)
    assert raised.value.code == EXIT_USAGE == 2
    captured = capsys.readouterr()
    assert captured.out == "" and "usage: invoice-extract" in captured.err


def test_without_json_the_exit_codes_are_those_of_0_3_0(
    inbox: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = _run([str(inbox), "--max-bytes", "2000"], capsys)
    assert code == 0  # a skipped file is not an error here
    data = json.loads(out)
    assert isinstance(data, list) and [invoice["source"] for invoice in data] == ["a-good.txt", "b-doubtful.txt"]
    assert _run([str(inbox), "--max-bytes", "2000", "--strict"], capsys)[0] == 1
    code, out, _ = _run([str(tmp_path / "nowhere")], capsys)
    assert code == 2 and out == ""
    code, out, _ = _run([str(inbox), "--max-bytes", "5"], capsys)
    assert code == 2 and out == ""


# --- streams ------------------------------------------------------------------------


def test_out_file_gets_the_object_and_stdout_stays_empty(
    inbox: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out_file = tmp_path / "out" / "result.json"
    code, out, err = _run([str(inbox), "--json", "--max-bytes", "2000", "--out", str(out_file)], capsys)
    assert code == 3 and out == ""
    assert _valid(json.loads(out_file.read_text(encoding="utf-8")))["status"] == "partial"
    assert f"written to {out_file.as_posix()}" in err


def test_refused_or_unwritable_out_is_an_input_error_with_json_on_stdout(
    inbox: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, err = _run([str(inbox), "--json", "--out", str(inbox / "a-good.txt")], capsys)
    data = _valid(json.loads(out))
    assert code == 4 and data["status"] == "error" and "would be overwritten" in data["error"]
    assert (inbox / "a-good.txt").read_bytes() == GOOD.encode()

    code, out, _ = _run([str(inbox), "--json", "--out", str(inbox / "new.txt")], capsys)
    assert code == 4 and "inside the input folder" in _valid(json.loads(out))["error"]
    assert not (inbox / "new.txt").exists()

    blocker = _file(tmp_path, "blocker", "a file where a folder is needed")
    code, out, _ = _run([str(inbox / "a-good.txt"), "--json", "--out", str(blocker / "result.json")], capsys)
    assert code == 4 and _valid(json.loads(out))["error"].startswith("cannot write")


def test_quiet_leaves_only_skips_and_errors_on_stderr(inbox: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, err = _run([str(inbox / "b-doubtful.txt"), "--json", "--quiet"], capsys)
    assert code == 0 and err == ""
    assert _valid(json.loads(out))["invoices"][0]["warnings"]  # the warnings are in the data either way
    code, _, err = _run([str(inbox), "--json", "--quiet", "--max-bytes", "2000"], capsys)
    assert code == 3 and err.splitlines() == [
        "invoice-extract: c-huge.txt: skipped (the file is 5,089 bytes; the limit is 2,000 bytes)"
    ]


@pytest.mark.parametrize("command", [[sys.executable, "-m", "invoice_extractor"], None])
def test_a_real_process_writes_only_json_to_stdout(inbox: Path, command: list[str] | None) -> None:
    """Started as another program would: an argument list, no shell, both streams captured."""
    if command is None:
        found = shutil.which("invoice-extractor", path=str(Path(sys.executable).parent))
        if found is None:
            pytest.skip("the console scripts are not installed next to this interpreter")
        command = [found]
    done = subprocess.run(  # noqa: S603
        [*command, str(inbox), "--json", "--max-bytes", "2000"], capture_output=True, timeout=120, check=False
    )
    assert done.returncode == 3
    text = done.stdout.decode("ascii")  # non-ASCII text is escaped, so any console encoding works
    data = _valid(json.loads(text))
    assert text.startswith("{") and text.rstrip().endswith("}")
    assert [invoice["source"] for invoice in data["invoices"]] == ["a-good.txt", "b-doubtful.txt"]
    assert b"skipped" in done.stderr and b"warning: b-doubtful.txt" in done.stderr


def test_non_ascii_text_is_escaped_in_the_object(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = _file(tmp_path, "umlaut.txt", GOOD.replace("Acme Ltd", "Müller & Søn ApS").replace("$", "€"))
    code, out, _ = _run([str(path), "--json", "--quiet"], capsys)
    assert code == 0 and out.isascii()
    invoice = json.loads(out)["invoices"][0]
    assert invoice["vendor"] == "Müller & Søn ApS" and invoice["currency"] == "EUR"


# --- schema -------------------------------------------------------------------------


def test_published_batch_schema_is_up_to_date(capsys: pytest.CaptureFixture[str]) -> None:
    published = (ROOT / "schema" / "batch.schema.json").read_text(encoding="utf-8")
    assert published == batch_schema_json(), "run: invoice-extract --schema --json > schema/batch.schema.json"
    assert main(["--schema", "--json"]) == 0
    assert capsys.readouterr().out == published
    schema = batch_schema()
    assert schema["required"] == TOP_KEYS
    assert schema["properties"]["schema_version"]["enum"] == [SCHEMA_VERSION]
    assert schema["$defs"]["failure"]["properties"]["kind"]["enum"] == [
        "unreadable", "too_large", "unsupported", "pdf_support_missing", "processing_error",
    ]  # fmt: skip


def test_the_schema_rejects_what_is_not_the_documented_shape(inbox: Path) -> None:
    data = extract_path(inbox, today=TODAY).to_dict()
    _valid(data)
    schema = batch_schema()
    for broken in (
        {**data, "schema_version": 2},
        {**data, "status": "fine"},
        {**data, "surprise": 1},
        {**data, "summary": {**data["summary"], "files": "3"}},
        {**data, "failures": [{"source": "x", "kind": "gone", "reason": "y"}]},
        {**data, "invoices": [{**data["invoices"][0], "total": "10.00"}]},
        {key: value for key, value in data.items() if key != "failures"},
    ):
        with pytest.raises(AssertionError):
            _check(broken, schema, schema)


def test_every_bundled_sample_fits_the_batch_schema() -> None:
    for folder in ("invoices", "holdout/invoices", "holdout2/invoices", "batch"):
        result = extract_path(ROOT / "samples" / folder, today=TODAY)
        assert result.status == "ok" and result.failures == []
        _valid(result.to_dict())


# --- the library --------------------------------------------------------------------


def test_library_entry_point(inbox: Path, tmp_path: Path) -> None:
    assert {"extract_path", "BatchResult", "Failure", "SCHEMA_VERSION"} <= set(invoice_extractor.__all__)
    result = extract_path(str(inbox), max_bytes=2000, today=TODAY)  # a string works as well as a Path
    assert isinstance(result, BatchResult) and result.status == "partial" and result.error is None
    assert result.failures == [Failure("c-huge.txt", "too_large", "the file is 5,089 bytes; the limit is 2,000 bytes")]
    assert [str(invoice.total) for invoice in result.invoices] == ["10.00", "12.00"]
    assert [invoice.source for invoice in result.with_warnings] == ["b-doubtful.txt"]

    one = extract_path(inbox / "a-good.txt", today=TODAY)
    assert one.status == "ok" and one.input == (inbox / "a-good.txt").as_posix()
    with pytest.raises(FileNotFoundError):
        extract_path(tmp_path / "nowhere")


def test_dayfirst_and_today_reach_the_extractor(tmp_path: Path) -> None:
    from datetime import date

    path = _file(tmp_path, "d.txt", GOOD.replace("2026-12-01", "03/04/2026"))
    assert str(extract_path(path, today=TODAY).invoices[0].invoice_date) == "2026-03-04"
    assert str(extract_path(path, dayfirst=True, today=TODAY).invoices[0].invoice_date) == "2026-04-03"
    early = extract_path(path, today=date(2026, 1, 1)).invoices[0]
    assert any("future" in warning for warning in early.warnings)


# --- the page -----------------------------------------------------------------------

_EXAMPLE = re.compile(r"^```text\n\$ invoice-extract ([^\n]+)\n(.*?)^```\n\nExit status: `(\d)`\.$", re.MULTILINE | re.DOTALL)
_VERSION = re.compile(r'"tool_version": "[^"]+"')


@pytest.fixture
def repo_copy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The bundled batch folder, with Unix line endings whatever the checkout did, as the current directory."""
    target = tmp_path / "samples" / "batch"
    target.mkdir(parents=True)
    for path in (ROOT / "samples" / "batch").iterdir():
        (target / path.name).write_bytes(path.read_bytes().replace(b"\r\n", b"\n"))
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _examples() -> list[tuple[str, str, int]]:
    return [(command, output, int(code)) for command, output, code in _EXAMPLE.findall(PAGE)]


def test_the_page_has_an_example_for_each_status() -> None:
    assert sorted(code for _, _, code in _examples()) == [0, 3, 4]


@pytest.mark.parametrize(("command", "expected", "status"), _examples(), ids=lambda value: str(value)[:50])
def test_documented_example_is_what_the_command_prints(
    command: str, expected: str, status: int, repo_copy: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, err = _run(shlex.split(command), capsys)
    assert code == status
    _valid(json.loads(out))
    # On Windows the message names the path with backslashes; the page shows a Unix run.
    shown = (err + out).replace("\\\\", "/").replace("\\", "/")
    current = f'"tool_version": "{__version__}"'
    assert _VERSION.sub(current, shown) == _VERSION.sub(current, expected)


def test_documented_python_prints_what_the_page_shows(repo_copy: Path) -> None:
    code, printed = re.search(r"^```python\n(.*?)^```\n\n```text\n(.*?)^```$", PAGE, re.MULTILINE | re.DOTALL).groups()  # type: ignore[union-attr]
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        exec(compile(code, "integration.md", "exec"), {"__name__": "__docs__"})  # noqa: S102
    assert out.getvalue() == printed


def test_the_page_documents_every_exit_code_key_kind_and_status() -> None:
    codes = PAGE[PAGE.index("## Exit codes") : PAGE.index("## The JSON object")]
    assert re.findall(r"^\| `(\d)` \|", codes, re.MULTILINE) == ["0", "1", "2", "3", "4"]
    keys = PAGE[PAGE.index("## The JSON object") : PAGE.index("## Examples")]
    assert re.findall(r"^\| `(\w+)` \|", keys, re.MULTILINE) == TOP_KEYS
    schema = batch_schema()
    for name in schema["$defs"]["failure"]["properties"]["kind"]["enum"] + schema["properties"]["status"]["enum"]:
        assert f"`{name}`" in PAGE, name
    for name in schema["$defs"]["summary"]["properties"]:
        assert f"`{name}`" in keys, name
    assert "## Stability" in PAGE and "0.4.x" in PAGE


def test_readme_has_a_stability_section_that_points_at_the_contract() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    section = readme[readme.index("## Stability") :].split("\n## ")[0]
    assert "0.x" in section and "0.4.x" in section and "docs/integration.md" in section


def test_both_command_names_are_installed_by_the_package() -> None:
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'invoice-extract = "invoice_extractor.cli:main"' in text
    assert 'invoice-extractor = "invoice_extractor.cli:main"' in text
