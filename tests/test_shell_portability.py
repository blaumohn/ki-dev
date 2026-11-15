"""Shell-Schnipsel müssen mit GNU- und BSD-Werkzeugen funktionieren."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TEXT_SUFFIXES = {
    ".py", ".sh", ".txt", ".md", ".toml", ".json", ".jsonl",
}
BARE_IN_PLACE = re.compile(r"\bsed\s+(?:-[A-Za-z]+\s+)*-i(?=\s|$)")
VARIABLE_SEQ = re.compile(
    r'\bseq\s+["\']?\$(?:[A-Za-z_][A-Za-z_0-9]*|\{[A-Za-z_][A-Za-z_0-9]*\})'
    r'["\']?\s*(?=\)|;|\d*[<>]|[|&#]|$)'
)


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
                if VARIABLE_SEQ.search(line):
                    findings.append(f"{path.relative_to(root)}:{number}")
    assert not findings, (
        "Nicht portabler Shell-Aufruf: " + ", ".join(findings)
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


@pytest.mark.parametrize("variable", ['"$N"', '$N', '"${N}"'])
def test_reports_seq_with_variable(
    tmp_path: Path, variable: str,
) -> None:
    scripts = tmp_path / "readme-scripts"
    scripts.mkdir()
    (scripts / "example.sh").write_text(
        f"# Beispiel\nfor n in $(seq {variable}); do :; done\n",
        encoding="utf-8",
    )
    with pytest.raises(
        AssertionError, match=r"readme-scripts/example\.sh:2",
    ):
        check_shell_portability(tmp_path)


def test_accepts_seq_with_fixed_bounds(tmp_path: Path) -> None:
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "example.sh").write_text(
        'seq 1 10\nseq "$N" 10 > rounds.txt\n', encoding="utf-8",
    )
    check_shell_portability(tmp_path)


@pytest.mark.parametrize("ending", [
    "> rounds.txt", "2> errors.txt", "| cat", "# Kommentar",
    "&& echo ok",
])
def test_reports_seq_before_shell_boundary(
    tmp_path: Path, ending: str,
) -> None:
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "example.sh").write_text(
        f'seq "$N" {ending}\n', encoding="utf-8",
    )
    with pytest.raises(AssertionError, match=r"tests/example\.sh:1"):
        check_shell_portability(tmp_path)
