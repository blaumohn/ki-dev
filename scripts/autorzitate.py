"""Zitate des Autors stehen als Daten in docs/zitate.toml.

Geprüft werden README und docs/entstehung in beiden Sprachen:

- Ein Zitatblock hat drei Zeilen: Zitat, leere ``>``-Zeile, Urheber mit
  Datum. Wortlaut und Datum stehen in docs/zitate.toml.
- Auf den Entstehungsseiten gilt das auch für Zitate in Tabellen; eine
  Datumsspalte ``TT.MM.`` passt zum Datum des Zitats.

Aufruf: ``python scripts/autorzitate.py`` (Exit 1 bei Abweichungen).
"""

from __future__ import annotations

import re
import sys
import tomllib
from pathlib import Path

DATA = "docs/zitate.toml"
# Dokument, Sprache, Zitate auch außerhalb von Blöcken prüfen.
DOCUMENTS = (
    ("README.md", "de", False),
    ("README.en.md", "en", False),
    ("docs/entstehung.de.md", "de", True),
    ("docs/entstehung.en.md", "en", True),
)
MARKS = {"de": ("„", "“"), "en": ("“", "”")}
AUTHOR = {
    "de": re.compile(r"^> — blaumohn, (\d\d\.\d\d\.\d{4})$"),
    "en": re.compile(
        r"^> — blaumohn, (\d\d\.\d\d\.\d{4}), translated from German$"
    ),
}
ROW_DATE = re.compile(r"^\| (\d\d\.\d\d\.) \|")
# Kürzere Anführungen sind Begriffe, keine Zitate.
MIN_INLINE = 20


def load(root: Path) -> list[dict]:
    with (root / DATA).open("rb") as stream:
        return tomllib.load(stream)["zitat"]


def problems(root: Path) -> list[str]:
    quotes = load(root)
    found = []
    for name, language, inline in DOCUMENTS:
        text = (root / name).read_text()
        known = {quote[language]: quote["datum"] for quote in quotes}
        found += [
            f"{name}: {problem}"
            for problem in document_problems(
                text, language, known, inline
            )
        ]
    return found


def document_problems(
    text: str, language: str, known: dict[str, str], inline: bool,
) -> list[str]:
    blocks, prose = split(text)
    found = []
    for block in blocks:
        found += block_problems(block, language, known)
    if inline:
        for line in prose:
            found += inline_problems(line, language, known)
    return found


def split(text: str) -> tuple[list[list[str]], list[str]]:
    """Zitatblöcke und übrige Zeilen, beides außerhalb von Code."""
    blocks, prose, current, fenced = [], [], [], False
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
        if not fenced:
            prose.append(line)
    return blocks + ([current] if current else []), prose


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


def inline_problems(
    line: str, language: str, known: dict[str, str],
) -> list[str]:
    opening, closing = MARKS[language]
    pattern = re.escape(opening) + r"([^" + closing + r"]*)" + closing
    row = ROW_DATE.match(line)
    found = []
    for quote in re.findall(pattern, line):
        if len(quote) < MIN_INLINE:
            continue
        if quote not in known:
            found.append(f"Zitat fehlt in {DATA}: {quote}")
        elif row and not known[quote].startswith(row[1]):
            found.append(
                f"Datum {row[1]} statt {known[quote]}: {quote}"
            )
    return found


def main() -> int:
    found = problems(Path(__file__).resolve().parents[1])
    for problem in found:
        print(problem, file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
