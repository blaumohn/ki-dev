"""Das Verzeichnis der Voraussetzungen bleibt an den Code gebunden."""

import importlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCUMENT = ROOT / "docs/voraussetzungen.de.md"
_REFERENCE = re.compile(r"\A`([a-z_.]+):([A-Za-z_.]+)`\Z")
_UNCHECKED = re.compile(r"\Aungeprüft: \S.*\Z")
REQUIRED = (
    "Beads-Speicher", "Grenzen", "Fähigkeit", "Schalter", "Beads-Ort",
    "Feldlänge", "Leitlinien", "Vorlauf-Tabelle", "Kriterien",
    "Nachprüfung", "Quellen", "stdin_file", "Programme", "Image",
    "Launcher", "Mounts", "Versionspins",
)


def _rows() -> list[list[str]]:
    text = DOCUMENT.read_text(encoding="utf-8")
    lines = [line for line in text.splitlines() if line.startswith("|")]
    header, rule, *rows = lines
    assert header.startswith("| Voraussetzung | Prüfung | Zeitpunkt |")
    assert set(rule) <= {"|", "-"}
    cells = [[cell.strip() for cell in row.strip("|").split("|")]
             for row in rows]
    assert all(len(row) == 4 for row in cells)
    return cells


def _resolve(module: str, name: str) -> object:
    target = importlib.import_module(module)
    for part in name.split("."):
        target = getattr(target, part)
    return target


def test_each_checked_prerequisite_names_an_existing_function():
    checked = [row for row in _rows() if row[1].startswith("`")]
    assert checked
    for requirement, check, *_ in checked:
        match = _REFERENCE.match(check)
        assert match, f"{requirement}: Prüfangabe {check!r}"
        assert callable(_resolve(*match.groups())), requirement


def test_each_unchecked_prerequisite_gives_a_reason():
    unchecked = [row for row in _rows() if not row[1].startswith("`")]
    assert unchecked
    for requirement, check, *_ in unchecked:
        assert _UNCHECKED.match(check), f"{requirement}: {check!r}"


def test_directory_lists_the_required_prerequisites():
    names = " ".join(row[0] for row in _rows())
    assert [word for word in REQUIRED if word not in names] == []


def test_front_matter_has_only_layout_and_title():
    text = DOCUMENT.read_text(encoding="utf-8")
    front, rest = text.removeprefix("---\n").split("\n---\n", 1)
    assert [line.split(":")[0] for line in front.splitlines()] == [
        "layout", "title",
    ]
    assert "<!--" not in rest
