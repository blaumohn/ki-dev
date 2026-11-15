"""Shell-Schnipsel müssen mit GNU und BSD sed funktionieren."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TEXT_SUFFIXES = {
    ".py", ".sh", ".txt", ".md", ".toml", ".json", ".jsonl",
}
BARE_IN_PLACE = re.compile(r"\bsed\s+(?:-[A-Za-z]+\s+)*-i(?=\s|$)")


def check_shell_portability(root: Path) -> None:
    findings = []
    for directory in (root / "tests", root / "readme-scripts"):
        for path in sorted(directory.rglob("*")):
            if not path.is_file() or path.suffix not in TEXT_SUFFIXES:
                continue
            lines = path.read_text(encoding="utf-8").splitlines()
            for number, line in enumerate(lines, 1):
                if BARE_IN_PLACE.search(line):
                    findings.append(f"{path.relative_to(root)}:{number}")
    assert not findings, (
        "sed mit -i ohne Suffix: " + ", ".join(findings)
    )


def test_shell_snippets_are_portable() -> None:
    check_shell_portability(ROOT)


def test_reports_file_and_line_for_missing_suffix(
    tmp_path: Path,
) -> None:
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "example.py").write_text(
        "# Beispiel\n" + "sed " + "-i 's/a/b/' datei\n",
        encoding="utf-8",
    )
    with pytest.raises(AssertionError, match=r"tests/example\.py:2"):
        check_shell_portability(tmp_path)


def test_accepts_suffix(tmp_path: Path) -> None:
    scripts = tmp_path / "readme-scripts"
    scripts.mkdir()
    (scripts / "example.sh").write_text(
        "sed -i.bak 's/a/b/' datei\n", encoding="utf-8"
    )
    check_shell_portability(tmp_path)
