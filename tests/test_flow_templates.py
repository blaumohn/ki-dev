"""Rollen- und Folgetexte liegen als Vorlagen, nicht im Code."""

from __future__ import annotations

from pathlib import Path

import pytest

from ki_dev.flow import templates

HANDOFF = Path(__file__).parent.parent / "src" / "ki_dev" / "handoff"


def test_missing_placeholder_value_is_an_error():
    with pytest.raises(KeyError, match="context"):
        templates.render("turns", "parent-section", id="e-1")


def test_render_fills_every_placeholder():
    text = templates.render(
        "turns", "parent-section", id="e-1", context="Ziel"
    )
    assert text == "Eltern-Abschnitt (e-1):\nZiel"


def test_role_texts_are_not_python_constants():
    for path in HANDOFF.glob("*.py"):
        source = path.read_text(encoding="utf-8")
        assert '"Rolle: ' not in source, path.name
        assert "Erneute Prüfung nach Korrekturen" not in source, (
            path.name
        )


ROOT = Path(__file__).parent.parent
REVIEW_TEMPLATES = ROOT / "src/ki_dev/flow/templates/review"


def _flat(path: Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split())


def test_materialize_writer_puts_cited_messages_first_and_blocks():
    text = _flat(REVIEW_TEMPLATES / "role-materialize.txt")
    assert (
        "Zitierte Nachrichten des Menschen (Quellenreferenzen, selbst "
        "lesen) gehen der Umschreibung im Vorgang vor; bei Widerspruch "
        "blocked."
    ) in text


def test_materialize_review_asks_with_class_source_not_fix():
    text = _flat(REVIEW_TEMPLATES / "review-materialize.txt")
    assert (
        "Menschenzitate gehen vor; Widerspruch: source statt fix."
    ) in text


@pytest.mark.parametrize(
    "name",
    [
        ".ki-dev/leitlinien/arbeitsregeln.de.yaml",
        "docs/arbeitsregeln.de.md",
    ],
)
def test_citation_rule_names_file_lines_and_separate_refs(name):
    text = _flat(ROOT / name)
    assert (
        "`L<n>` ist die 1-basierte Zeile der Transkriptdatei "
        "einschließlich Kopfzeile"
    ) in text
    assert (
        "Problemstellen und Lösungsstellen erhalten getrennte Verweise"
    ) in text
