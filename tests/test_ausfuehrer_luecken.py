"""Die Lückentabelle in docs/ausfuehrer-luecken.de.md deckt jeden
Kontextbaustein aus ``BLOCKS`` mit genau einer Zeile ab."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from ki_dev.ops.context.blocks import BLOCKS

DOC = Path(__file__).parent.parent / "docs" / "ausfuehrer-luecken.de.md"
SECTION = "## Techniken von ki-dev step im Betrieb"
ROW = re.compile(r"^\| `([a-z_]+)` \|", re.M)
TECHNIQUES = (
    "Basisgrenze", "Vorlauf mit Bericht", "Sitzungsimport",
    "Rückmeldung", "Prüfsteuerung",
)


def _section() -> str:
    text = DOC.read_text(encoding="utf-8")
    assert SECTION in text
    return text.split(SECTION, 1)[1].split("\n## ", 1)[0]


def test_jeder_baustein_genau_eine_zeile() -> None:
    names = Counter(ROW.findall(_section()))
    missing = sorted(set(BLOCKS) - set(names))
    doubled = sorted(n for n, c in names.items() if c > 1)
    assert not missing, f"Zeile fehlt: {missing}"
    assert not doubled, f"Zeile doppelt: {doubled}"


def test_step_techniken_haben_zeilen() -> None:
    rows = [
        line for line in _section().splitlines()
        if line.startswith("| ")
    ]
    for technique in TECHNIQUES:
        hits = [r for r in rows if r.startswith(f"| {technique}")]
        assert len(hits) == 1, technique


def test_leitlinien_verweisen_auf_8l7p() -> None:
    row = next(
        line for line in _section().splitlines()
        if line.startswith("| `guidelines` |")
    )
    assert "ki-dev-ablauf-8l7p" in row
