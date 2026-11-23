"""README: „Von wem“ und der Einstieg in „Probleme und Beispiele“."""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

# `limit`: Zeichenzahl des Einstiegs im Stand 6f49905 (nach
# ki-dev-ablauf-sd2d.6.8); der Einstieg wird nicht länger.
DOCUMENTS = (
    {
        "name": "README.md",
        "by_whom": "- **Von wem:**",
        "contents": "## Inhalt",
        "self": "#ki-dev-an-sich-selbst",
        "heading": "## Probleme und Beispiele",
        "first": "### Umsetzung prüfen",
        "layers": ("Ablauf", "Profil", "Vorgang", "Ops"),
        "ops": "docs/ablaufpakete.de.md#paket-mit-eigener-operation",
        "limit": 853,
    },
    {
        "name": "README.en.md",
        "by_whom": "- **By whom:**",
        "contents": "## Contents",
        "self": "README.md#ki-dev-an-sich-selbst",
        "heading": "## Problems and examples",
        "first": "### Check the implementation",
        "layers": ("Flow", "Profile", "Task", "Ops"),
        "ops": "docs/ablaufpakete.de.md#paket-mit-eigener-operation",
        "limit": 873,
    },
)


def between(text: str, start: str, end: str) -> str:
    begin = text.index(start)
    return text[begin:text.index(end, begin)]


def intro(doc: dict) -> str:
    text = (ROOT / doc["name"]).read_text()
    return between(text, doc["heading"], doc["first"])


@pytest.mark.parametrize("doc", DOCUMENTS, ids=lambda doc: doc["name"])
def test_by_whom_names_ki_dev_itself(doc):
    text = (ROOT / doc["name"]).read_text()
    entry = between(text, doc["by_whom"], doc["contents"])
    assert "ki-dev" in entry.removeprefix(doc["by_whom"])
    assert f"]({doc['self']})" in entry


@pytest.mark.parametrize("doc", DOCUMENTS, ids=lambda doc: doc["name"])
def test_problems_intro_names_layers_and_ops(doc):
    section = intro(doc)
    for layer in doc["layers"]:
        assert f"**{layer}" in section
    assert f"]({doc['ops']})" in section
    body = section.removeprefix(doc["heading"]).strip()
    listed = any(line.startswith("- ") for line in body.splitlines())
    assert len(body.split("\n\n")) >= 2 or listed


@pytest.mark.parametrize("doc", DOCUMENTS, ids=lambda doc: doc["name"])
def test_problems_intro_is_not_longer_than_before(doc):
    assert len(intro(doc)) <= doc["limit"]
