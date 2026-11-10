"""Halt-Auszug im Minimalbeispiel: aus dem echten Lauf, nicht erfunden.

Das Minimalbeispiel zeigt gekürzt, wie der letzte Lauf mit echten
Agenten anhielt. Jede Zeile des Auszugs (ohne das Kürzungszeichen
``…``) muss Anfang einer Zeile der vollständigen ``history``-Ausgabe
in Schritt 5 sein; die setzt ``make readme-live``. Nach einem neuen
Echtlauf den Auszug an die neue Ausgabe anpassen.
"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LEADS = {
    "README.md": "So hielt der letzte Lauf mit echten Agenten an",
    "README.en.md": "This is how the last run with real agents halted",
}
FULL = "$ ki-dev -f implement history version-fix\n"


def text_block_after(text: str, marker: str) -> list[str]:
    start = text.index(marker)
    match = re.search(r"```text\n(.*?)```", text[start:], re.S)
    assert match, f"kein text-Block nach {marker!r}"
    return match.group(1).splitlines()


@pytest.mark.parametrize("document", sorted(LEADS))
def test_halt_excerpt_matches_live_history(document):
    text = (ROOT / document).read_text(encoding="utf-8")
    excerpt = text_block_after(text, LEADS[document])
    start = text.index(FULL) + len(FULL)
    full = text[start : text.index("```", start)].splitlines()
    assert len(excerpt) >= 3, f"{document}: Auszug zu kurz"
    for line in excerpt:
        prefix = line.removesuffix("…").rstrip()
        found = any(candidate.startswith(prefix) for candidate in full)
        assert found, (
            f"{document}: {line!r} steht nicht in der history-Ausgabe "
            "von Schritt 5"
        )
