"""Zitate des Autors in der README: Wortlaut, Block, Urheber, Datum."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

# Wortlaut und Datum, vom Autor bestätigt (ki-dev-ablauf-sd2d.6.8).
QUOTES = (
    (
        "Ich habe ki-dev gebaut, um mit ein paar Basis-Konten "
        "wirksam mit KI-Agenten entwickeln zu können.",
        "18.11.2026",
    ),
    (
        "Mit Projektverwaltungs-Graph, Rollen und Abläufen kann man "
        "mit einer Zustandsmaschine den Kontext für ein Modell geben.",
        "20.11.2026",
    ),
    (
        "Zum Kellner: Ich habe einen Fisch bestellt, und Sie bringen "
        "mir ein Kilo Erdnüsse!",
        "19.11.2026",
    ),
    (
        "Agenten hören in solchen Fällen nicht von selbst auf, sondern "
        "versuchen nur weitere Wege: hoher Token-Verbrauch.",
        "19.09.2026",
    ),
    (
        "Globale Prompts wie AGENTS.md heißen großer Overhead und "
        "Inkohärenz: Es braucht parametrisiertes Prompting.",
        "25.10.2026",
    ),
    (
        "Die Übergabe kann die Prompts und Anforderungen je nach Rolle "
        "geben: Dann muss nicht jeder Agent Tokens verbrauchen für: "
        "‚Betrifft das mich?‘",
        "23.09.2026",
    ),
    (
        "80 % der Tokens für fünf Stunden in einer halben Stunde: Das "
        "ist ein Token-Werfer. Kein Verhältnis zwischen Ergebnis und "
        "Verbrauch.",
        "16.09.2026",
    ),
    (
        "Eine Planungssitzung hat nach der Kompaktion kein "
        "vollständiges Transkript: 80 % der Planung sind Müll.",
        "08.09.2026",
    ),
)
REMOVED = (
    "ki-dev ist der Motor",
    "ki-dev is the engine",
    "Zombie-Umsetzungen",
    "zombie implementations",
    "Nicht lösbar heißt",
    "Unsolvable means",
    "Ein Vorgang soll nur enthalten",
    "A task should contain only",
    "Zitate des Autors",
    "The author's words",
)
DOCUMENTS = (
    ("README.md", "„", ""),
    ("README.en.md", "“", ", translated from German"),
)


def quoted(line: str) -> bool:
    """`>`-Zeile, auch eingerückt (etwa ` > …` oder in einer Liste)."""
    return line.lstrip(" ").startswith(">")


def fence(line: str) -> bool:
    return line.lstrip(" ").startswith("```")


def blockquotes(text: str) -> list[list[str]]:
    """Zusammenhängende `>`-Zeilen außerhalb von Codeblöcken.

    Die Zeilen bleiben ungekürzt: Eine eingerückte Zeile besteht die
    genauen Formprüfungen unten nicht.
    """
    blocks, current, fenced = [], [], False
    for line in text.splitlines():
        if fence(line):
            fenced = not fenced
        if not fenced and quoted(line):
            current.append(line)
            continue
        if current:
            blocks.append(current)
            current = []
    return blocks + ([current] if current else [])


def prose(text: str) -> list[str]:
    """Zeilen außerhalb von Code- und Zitatblöcken."""
    lines, fenced = [], False
    for line in text.splitlines():
        if fence(line):
            fenced = not fenced
        elif not fenced and not quoted(line):
            lines.append(line)
    return lines


@pytest.mark.parametrize("name,opening,suffix", DOCUMENTS)
def test_every_author_quote_is_a_block_with_author_and_date(
    name, opening, suffix,
):
    text = (ROOT / name).read_text()
    blocks = blockquotes(text)
    assert [block[-1] for block in blocks] == [
        f"> — blaumohn, {date}{suffix}" for _, date in QUOTES
    ]
    for block in blocks:
        assert len(block) == 3
        assert block[0].startswith(f"> {opening}")
        assert block[1] == ">"
    # Kein Zitat des Autors steht außerhalb eines Zitatblocks.
    outside = [line for line in prose(text) if line.startswith(opening)]
    assert not outside


@pytest.mark.parametrize("line", (
    " > „Ich habe ki-dev gebaut …“",
    "   > „Ich habe ki-dev gebaut …“",
    "  > „Ich habe ki-dev gebaut …“",
))
def test_indented_quote_counts_as_block(line):
    text = (ROOT / "README.md").read_text()
    extra = text.replace("\n## Inhalt", f"\n{line}\n\n## Inhalt", 1)
    blocks = blockquotes(extra)
    assert len(blocks) == len(blockquotes(text)) + 1
    assert [line] in blocks


def test_german_quotes_are_literal_and_in_order():
    blocks = blockquotes((ROOT / "README.md").read_text())
    assert [block[0] for block in blocks] == [
        f"> „{sentence}“" for sentence, _ in QUOTES
    ]


@pytest.mark.parametrize("name,heading", (
    ("README.md", "## Inhalt"), ("README.en.md", "## Contents"),
))
def test_head_has_exactly_two_quotes_and_names_the_handoff_sources(
    name, heading,
):
    head = (ROOT / name).read_text().split(heading)[0]
    assert len(blockquotes(head)) == 2
    sources = {
        "README.md": "aus Vorgang,\nRolle und Zustand des Ablaufs",
        "README.en.md": (
            "from the\ntask, the role and the state of the flow"
        ),
    }
    assert sources[name] in head


@pytest.mark.parametrize("name", ("README.md", "README.en.md"))
def test_removed_sentences_are_gone(name):
    text = (ROOT / name).read_text()
    assert not [item for item in REMOVED if item in text]


@pytest.mark.parametrize("name,heading,anchor", (
    ("README.md", "Den Kontext je Schritt geben",
     "den-kontext-je-schritt-geben"),
    ("README.en.md", "Give the context per step",
     "give-the-context-per-step"),
))
def test_third_view_heading_and_contents_entry(name, heading, anchor):
    text = (ROOT / name).read_text()
    assert f"\n### {heading}\n" in text
    assert f"  - [{heading}](#{anchor})" in text
    section = text.split(f"### {heading}\n")[1].split("\n### ")[0]
    assert len(re.findall(r"^<!-- zitat: ", section, re.MULTILINE)) == 3
