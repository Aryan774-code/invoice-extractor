"""Print the section of CHANGELOG.md for one version: the notes of a release.

    python scripts/changelog_section.py 0.3.0

Exits with status 1 when the changelog has no section for that version.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

CHANGELOG = Path(__file__).resolve().parent.parent / "CHANGELOG.md"


def section(version: str, text: str) -> str | None:
    """Return the body of the ``## <version>`` section, without its heading."""
    match = re.search(rf"^## {re.escape(version)}(?: - .*)?$", text, re.MULTILINE)
    if match is None:
        return None
    following = re.search(r"^## ", text[match.end() :], re.MULTILINE)
    end = match.end() + following.start() if following else len(text)
    return text[match.end() : end].strip() + "\n"


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    if len(arguments) != 1:
        print("usage: changelog_section.py VERSION", file=sys.stderr)
        return 2
    body = section(arguments[0].removeprefix("v"), CHANGELOG.read_text(encoding="utf-8"))
    if body is None:
        print(f"CHANGELOG.md has no section for {arguments[0]}", file=sys.stderr)
        return 1
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(body)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
