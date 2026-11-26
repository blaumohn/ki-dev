"""Zitate des Autors stehen als Daten in docs/zitate.toml.

In beiden READMEs hat ein Zitatblock drei Zeilen: Zitat, leere
``>``-Zeile, Urheber mit Datum. Wortlaut und Datum stehen in
docs/zitate.toml.

Aufruf: ``python scripts/autorzitate.py`` (Exit 1 bei Abweichungen).
"""

from __future__ import annotations

import re
import sys
import tomllib
from pathlib import Path

DATA = "docs/zitate.toml"
DOCUMENTS = (
    ("README.md", "de"),
    ("README.en.md", "en"),
)
MARKS = {"de": ("„", "“"), "en": ("“", "”")}
AUTHOR = {
    "de": re.compile(r"^> — blaumohn, (\d\d\.\d\d\.\d{4})$"),
    "en": re.compile(
        r"^> — blaumohn, (\d\d\.\d\d\.\d{4}), translated from German$"
    ),
}


def load(root: Path) -> list[dict]:
    with (root / DATA).open("rb") as stream:
        return tomllib.load(stream)["zitat"]


def problems(root: Path) -> list[str]:
    quotes = load(root)
    found = []
    for name, language in DOCUMENTS:
        text = (root / name).read_text()
        known = {quote[language]: quote["datum"] for quote in quotes}
        found += [
            f"{name}: {problem}"
            for problem in document_problems(text, language, known)
        ]
    return found


def document_problems(
    text: str, language: str, known: dict[str, str],
) -> list[str]:
    return [
        problem
        for block in quote_blocks(text)
        for problem in block_problems(block, language, known)
    ]


def quote_blocks(text: str) -> list[list[str]]:
    """Zitatblöcke außerhalb von Code."""
    blocks, current, fenced = [], [], False
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("```"):
            fenced = not fenced
        if not fenced and line.startswith(">"):
            current.append(line)
            continue
        if current:
            blocks.append(current)
            current = []
    if current:
        blocks.append(current)
    return blocks


def block_problems(
    block: list[str], language: str, known: dict[str, str],
) -> list[str]:
    opening, closing = MARKS[language]
    first = block[0]
    author = AUTHOR[language].match(block[-1])
    formed = (
        len(block) == 3 and block[1] == ">" and author
        and first.startswith(f"> {opening}")
        and first.endswith(closing)
    )
    if not formed:
        return [f"Zitatblock ohne Form Zitat/Urheber/Datum: {first}"]
    quote = first[len(f"> {opening}"):-len(closing)]
    if quote not in known:
        return [f"Zitat fehlt in {DATA}: {quote}"]
    if known[quote] != author[1]:
        return [
            f"Datum {author[1]} statt {known[quote]}: {quote}"
        ]
    return []


def main() -> int:
    found = problems(Path(__file__).resolve().parents[1])
    for problem in found:
        print(problem, file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
