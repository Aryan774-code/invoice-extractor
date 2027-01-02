"""The documentation is checked against the code: examples are run, options and links are looked up."""

from __future__ import annotations

import contextlib
import io
import re
import shlex
import shutil
from pathlib import Path

import pytest

from invoice_extractor import __version__
from invoice_extractor.cli import build_parser, main

ROOT = Path(__file__).resolve().parent.parent
DOCS = ("README.md", "docs/tutorial.md", "docs/reference.md", "docs/formats.md", "docs/accuracy.md",
        "docs/integration.md", "docs/troubleshooting.md", "SECURITY.md", "CONTRIBUTING.md", "CHANGELOG.md")  # fmt: skip
WITH_EXAMPLES = ("README.md", "docs/tutorial.md")
_BLOCK = re.compile(r"^```(\w*)\n(.*?)^```$", re.MULTILINE | re.DOTALL)


def _read(name: str) -> str:
    # Universal newlines: a Windows checkout with \r\n reads the same.
    return (ROOT / name).read_text(encoding="utf-8")


def _blocks(name: str) -> list[tuple[str, str]]:
    """Return the fenced blocks of a document as (language, text)."""
    return [(match[1], match[2]) for match in _BLOCK.finditer(_read(name))]


def _commands() -> list[tuple[str, str, str]]:
    """Every ``$ invoice-extract ...`` example: (document, command, expected output)."""
    found = []
    for name in WITH_EXAMPLES:
        for language, text in _blocks(name):
            if language == "text" and text.startswith("$ invoice-extract "):
                command, _, output = text.partition("\n")
                found.append((name, command.removeprefix("$ invoice-extract "), output))
    return found


@pytest.fixture
def repo_copy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A folder with the bundled samples in it, as the current directory."""
    shutil.copytree(ROOT / "samples" / "invoices", tmp_path / "samples" / "invoices")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_there_are_examples_to_run() -> None:
    documents = {name for name, _, _ in _commands()}
    assert documents == set(WITH_EXAMPLES)
    assert len(_commands()) >= 5


@pytest.mark.parametrize(("name", "command", "expected"), _commands(), ids=lambda value: str(value)[:60])
def test_documented_command_prints_what_the_document_shows(
    name: str, command: str, expected: str, repo_copy: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(shlex.split(command))
    captured = capsys.readouterr()
    assert code == 0
    # The documents show stderr (warnings, summary) first, then the data.
    assert captured.err + captured.out == expected, f"{name}: $ invoice-extract {command}"
    if "--out" in command:
        assert (repo_copy / "out" / "invoices.csv").read_text(encoding="utf-8").count("\n") > 33


@pytest.mark.parametrize("name", WITH_EXAMPLES)
def test_documented_python_runs_and_prints_what_follows(name: str, repo_copy: Path) -> None:
    blocks = _blocks(name)
    ran = 0
    for index, (language, code) in enumerate(blocks):
        if language != "python" or "print(" not in code:
            continue
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            exec(compile(code, f"{name} block {index}", "exec"), {"__name__": "__docs__"})  # noqa: S102
        ran += 1
        following = blocks[index + 1] if index + 1 < len(blocks) else ("", "")
        if following[0] == "text" and not following[1].startswith("$"):
            assert printed.getvalue() == following[1], name
        else:
            assert printed.getvalue().strip(), name
    assert ran >= 1


def test_every_command_line_option_is_in_the_reference() -> None:
    reference = _read("docs/reference.md")
    readme = _read("README.md")
    options = [option for action in build_parser()._actions for option in action.option_strings]
    assert {"--format", "--json", "--out", "--dayfirst", "--strict", "--max-bytes", "--quiet", "--schema"} <= set(options)
    for option in options:
        assert f"`{option}`" in reference, f"{option} is not described in docs/reference.md"
        assert f"`{option}" in readme, f"{option} is not in the README's option table"
    for action in build_parser()._actions:
        for choice in action.choices or ():
            assert f"`{choice}`" in reference, f"the value {choice} is not in docs/reference.md"
        if action.default not in (None, False, "==SUPPRESS==") and action.option_strings:
            assert f"`{action.default}`" in reference, f"the default of {action.option_strings[0]} is not documented"


def test_reference_lists_every_exit_code_and_csv_column() -> None:
    from invoice_extractor.export import CSV_COLUMNS

    reference = _read("docs/reference.md")
    section = reference[reference.index("## Exit codes") : reference.index("## Output streams")]
    assert re.findall(r"^\| `(\d)` \|", section, re.MULTILINE) == ["0", "1", "2", "3", "4"]
    columns = reference[reference.index("## CSV output") : reference.index("## Library")]
    assert re.findall(r"`([a-z_]+)`", columns.split("\n\n")[1]) == CSV_COLUMNS


def test_exit_codes_are_as_documented(repo_copy: Path, capsys: pytest.CaptureFixture[str]) -> None:
    sample = "samples/invoices/tidewater-TL-88213.txt"
    assert main([sample, "--quiet"]) == 0
    assert main([sample, "--quiet", "--strict"]) == 1
    assert main(["samples/invoices/brightleaf-INV-2041.txt", "--quiet", "--strict"]) == 0
    assert main(["no-such-file.txt"]) == 2
    (repo_copy / "notes.md").write_text("not an invoice", encoding="utf-8")
    assert main(["notes.md"]) == 2
    assert main([sample, "--out", sample]) == 2
    capsys.readouterr()


def test_readme_links_to_every_document_and_stays_short() -> None:
    readme = _read("README.md")
    for name in ("docs/tutorial.md", "docs/reference.md", "docs/integration.md", "docs/troubleshooting.md",
                 "SECURITY.md", "CONTRIBUTING.md"):  # fmt: skip
        assert f"]({name})" in readme, f"the README does not link to {name}"
    assert len(readme.splitlines()) <= 320
    assert "github.com/Aryan774-code/invoice-extractor/releases" in readme
    assert "Do **not** run `pip install invoice-extractor`" in readme


@pytest.mark.parametrize("name", DOCS)
def test_relative_links_point_at_files_that_exist(name: str) -> None:
    text = _read(name)
    base = (ROOT / name).parent
    for target in re.findall(r"\]\((?!https?://|#|mailto:)([^)#\s]+)(?:#[^)]*)?\)", text):
        assert (base / target).exists(), f"{name} links to {target}, which does not exist"


@pytest.mark.parametrize("name", [doc for doc in DOCS if doc != "CHANGELOG.md"])
def test_documents_do_not_hard_code_a_test_count(name: str) -> None:
    assert not re.search(r"\b\d+\s+(?:unit\s+)?tests\b", _read(name)), name


def test_changelog_has_a_dated_section_for_this_version() -> None:
    assert re.search(rf"^## {re.escape(__version__)} - \d{{4}}-\d{{2}}-\d{{2}}$", _read("CHANGELOG.md"), re.MULTILINE)
    assert f"invoice_extractor-{__version__}-py3-none-any.whl" in _read("README.md")


# --- release ---------------------------------------------------------------------------


def _load(name: str) -> object:
    import importlib.util

    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_release_notes_are_the_changelog_section_of_this_version(capsys: pytest.CaptureFixture[str]) -> None:
    script = _load("changelog_section")
    assert script.main([__version__]) == 0  # type: ignore[attr-defined]
    notes = capsys.readouterr().out
    assert notes.startswith("Two corrections of values that were wrong without a warning.") and "### Fixed" in notes
    assert "## 0.5.6" not in notes and "The output is unchanged." not in notes
    assert script.main([f"v{__version__}"]) == 0  # type: ignore[attr-defined]
    assert capsys.readouterr().out == notes
    assert script.main(["9.9.9"]) == 1  # type: ignore[attr-defined]
    assert "no section for 9.9.9" in capsys.readouterr().err
    assert script.section("1.0", "# C\n\n## 1.0 - 2027-01-01\n\nLast.\n") == "Last.\n"  # type: ignore[attr-defined]


def test_release_workflow_reads_the_version_the_package_reports() -> None:
    workflow = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    pattern = re.search(r"re\.search\(r'([^']+)'", workflow)
    assert pattern is not None
    source = (ROOT / "src" / "invoice_extractor" / "__init__.py").read_text(encoding="utf-8")
    found = re.search(pattern[1].replace('\\"', '"'), source)
    assert found is not None and found.group(1) == __version__
    assert 'tags: ["v*"]' in workflow and "contents: write" in workflow and "twine check" in workflow


def test_a_release_waits_for_the_tests() -> None:
    workflows = ROOT / ".github" / "workflows"
    release = (workflows / "release.yml").read_text(encoding="utf-8")
    tests = (workflows / "tests.yml").read_text(encoding="utf-8")
    assert "  workflow_call:" in tests
    assert "  tests:\n    uses: ./.github/workflows/tests.yml\n" in release
    assert "  release:\n    needs: tests " in release
