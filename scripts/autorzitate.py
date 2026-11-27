"""Prüft die Autorzitate beider READMEs gegen docs/zitate.toml.

Ein Zitat steht als Zitatblock (``> „…“ (TT.MM.)``) oder als
Listenpunkt mit fetter Bezeichnung (``- **Thema:** „…“ (TT.MM.)``).
"""

from __future__ import annotations

import re
import sys
import tomllib
from collections.abc import Iterable, Iterator
from datetime import datetime
from pathlib import Path

from jsonschema import Draft202012Validator, ValidationError
from markdown_it import MarkdownIt
from markdown_it.tree import SyntaxTreeNode

DATA = "docs/zitate.toml"
DOCUMENTS = (
    ("README.md", "de"),
    ("README.en.md", "en"),
)
MARKS = {"de": ("„", "“"), "en": ("“", "”")}
SHORT_DATE = r"[0-9]{2}\.[0-9]{2}\."
QUOTE = {
    language: rf"{opening}(.+){closing}[ \t]+\(({SHORT_DATE})\)[ \t]*"
    for language, (opening, closing) in MARKS.items()
}
BLOCK_QUOTE = {
    language: re.compile(pattern) for language, pattern in QUOTE.items()
}
LIST_QUOTE = {
    language: re.compile(r"[ \t]+" + pattern)
    for language, pattern in QUOTE.items()
}
SOURCE_REFERENCE = re.compile(
    r"^bd:[a-z0-9]+(?:\.[0-9]+)*#L([1-9][0-9]*)-L([1-9][0-9]*)\Z"
)

_TEXT_FIELD = {"type": "string", "pattern": r"\S"}
CATALOG_SCHEMA = Draft202012Validator(
    {
        "type": "object",
        "required": ["zitat"],
        "additionalProperties": False,
        "properties": {
            "zitat": {
                "type": "array",
                "minItems": 1,
                "items": {
                    "type": "object",
                    "required": ["de", "en", "datum", "quelle"],
                    "additionalProperties": False,
                    "properties": {
                        "de": _TEXT_FIELD,
                        "en": _TEXT_FIELD,
                        "datum": {
                            "type": "string",
                            "pattern": rf"^{SHORT_DATE}[0-9]{{4}}\Z",
                        },
                        "quelle": {
                            "type": "string",
                            "pattern": SOURCE_REFERENCE.pattern,
                        },
                    },
                },
            },
        },
    }
)


def problems(root: Path) -> list[str]:
    try:
        with (root / DATA).open("rb") as stream:
            catalog = tomllib.load(stream)
    except OSError:
        return [f"{DATA}: Katalog nicht lesbar"]
    except (tomllib.TOMLDecodeError, UnicodeDecodeError):
        return [f"{DATA}: ungültige TOML-Daten"]

    if errors := catalog_problems(catalog):
        return errors

    found = []
    for name, language in DOCUMENTS:
        try:
            content = (root / name).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            found.append(f"{name}: README nicht als UTF-8 lesbar")
            continue
        known = {
            (quote[language], quote["datum"][:6])
            for quote in catalog["zitat"]
        }
        found.extend(
            f"{name}: {problem}"
            for problem in document_problems(content, language, known)
        )
    return found


def catalog_problems(catalog: dict) -> list[str]:
    try:
        CATALOG_SCHEMA.validate(catalog)
    except ValidationError as error:
        return [schema_problem(error)]

    found = []
    for index, quote in enumerate(catalog["zitat"]):
        path = f"{DATA}: zitat[{index}]"
        try:
            datetime.strptime(quote["datum"], "%d.%m.%Y")
        except ValueError:
            found.append(f"{path}.datum: ungültiges Kalenderdatum")
        source = SOURCE_REFERENCE.fullmatch(quote["quelle"])
        assert source is not None  # Das Schema prüft dasselbe Muster.
        first, last = source.groups()
        if (len(first), first) > (len(last), last):
            found.append(f"{path}.quelle: umgekehrter Zeilenbereich")
    return found


def schema_problem(error: ValidationError) -> str:
    path = error.json_path.removeprefix("$.")
    if error.validator == "required":
        missing = next(
            field for field in error.validator_value
            if field not in error.instance
        )
        field_path = missing if path == "$" else f"{path}.{missing}"
        return f"{DATA}: {field_path}: Pflichtfeld fehlt"
    return f"{DATA}: {path}: ungültige Katalogangabe"


def document_problems(
    content: str, language: str, known: set[tuple[str, str]],
) -> list[str]:
    quotes = list(document_quotes(content, language))
    if not quotes:
        return ["Keine Zitate gefunden"]

    seen = set()
    found = []
    known_wording = {wording for wording, _ in known}
    for line, wording, date in quotes:
        if (wording, date) in known:
            seen.add((wording, date))
        elif wording in known_wording:
            found.append(f"Zeile {line}: Datum weicht vom Katalog ab")
        else:
            found.append(f"Zeile {line}: Zitatwortlaut fehlt in {DATA}")
    if missing := known - seen:
        found.append(f"Katalogzitate fehlen ({len(missing)})")
    return found


def document_quotes(
    content: str, language: str,
) -> Iterator[tuple[int, str, str]]:
    tree = SyntaxTreeNode(MarkdownIt("commonmark").parse(content))
    for node in tree.walk():
        if node.type not in {"list_item", "blockquote"}:
            continue
        for paragraph in node.children:
            if paragraph.type != "paragraph":
                continue
            inline = paragraph.children[0]
            if node.type == "list_item":
                match = inline_quote(inline, LIST_QUOTE[language])
            else:
                match = BLOCK_QUOTE[language].fullmatch(
                    inline_text(inline.children)
                )
            if match:
                yield paragraph.map[0] + 1, match[1], match[2]


def inline_quote(
    inline: SyntaxTreeNode, pattern: re.Pattern[str],
) -> re.Match[str] | None:
    parts = iter(inline.children)
    label = next(
        (
            part for part in parts if part.type != "html_inline"
            and (part.type != "text" or part.content.strip())
        ),
        None,
    )
    if label is None or label.type != "strong":
        return None
    heading = inline_text(label.children)
    if not heading.endswith(":") or not heading[:-1].strip():
        return None
    return pattern.fullmatch(inline_text(parts))


def inline_text(parts: Iterable[SyntaxTreeNode]) -> str:
    text = []
    for part in parts:
        if part.type in {"text", "code_inline"}:
            text.append(part.content)
        elif part.type in {"softbreak", "hardbreak"}:
            text.append(" ")
        elif part.type in {"em", "strong", "link"}:
            text.append(inline_text(part.children))
    return "".join(text)


def main() -> int:
    found = problems(Path(__file__).resolve().parents[1])
    for problem in found:
        print(problem, file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
