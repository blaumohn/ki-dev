"""Leitlinien als Daten: Vertrag, feste Auswahl je Rolle, Rendering.

Reiner Kern ohne Dateizugriff. Lesen und YAML-Parsing liegen in
``guidelines_source``; dieses Modul erhält bereits geparste
Daten und prüft sie gegen den Vertrag (Draft202012Validator plus
benannte Referenzprüfung).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from jsonschema import Draft202012Validator, ValidationError

from ki_dev.flow.templates import lines as lines_of
from ki_dev.ops.context.contract import (
    NONEMPTY_TEXT_SCHEMA,
    TEXTS,
    one_line,
)


@dataclass(frozen=True)
class GuidelineSource:
    """YAML-Quelle und Seite; ausgelieferte: ``ki_dev:NAME``, None."""

    path: PurePosixPath
    document: PurePosixPath | None


GENERATOR = "scripts/render-guidelines.py"


@dataclass(frozen=True)
class GuidelineSection:
    """Ein ausgewählter Abschnitt samt Quellenkennzeichnung."""

    source: str
    id: str
    text: str


class NoGuidelineSources(tuple):
    """Explizit leere Quellenliste des Repos, keine leere Auswahl."""


@dataclass(frozen=True)
class GuidelineDocument:
    """Vertragsgemäß geprüfte Leitlinie aus einer YAML-Quelle."""

    source: GuidelineSource
    title: str
    permalink: str
    sections: tuple[tuple[str, str], ...]
    common: tuple[str, ...]
    roles: dict[str, dict[str, tuple[str, ...]]]
    page_classes: dict[str, str] = field(default_factory=dict)


class GuidelineContractError(ValueError):
    """Leitlinienquelle verletzt den YAML-Vertrag."""

    def __init__(
        self, source: PurePosixPath, problems: tuple[str, ...]
    ):
        super().__init__("; ".join(problems))
        self.source = source
        self.problems = problems


_SINGLE_LINE_SCHEMA = {
    "type": "string",
    "pattern": r"^[^\r\n]*\S[^\r\n]*$",
}
ID_SCHEMA = {"type": "string", "pattern": r"^[a-z0-9][a-z0-9-]*$"}
_ID_LIST_SCHEMA = {"type": "array", "items": ID_SCHEMA}
_PAGE_CLASS_SCHEMA = {"type": "string", "pattern": r"^[a-z][a-z0-9-]*$"}
_ROLE_NAME_SCHEMA = {
    "type": "string", "pattern": r"^[a-z_]+\.[a-z_]+$"
}
_ROLE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["sections"],
    "properties": {
        "common": _ID_LIST_SCHEMA,
        "sections": _ID_LIST_SCHEMA,
    },
}
_SECTION_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["id", "text"],
    "properties": {
        "id": ID_SCHEMA,
        "text": NONEMPTY_TEXT_SCHEMA,
        "page_class": _PAGE_CLASS_SCHEMA,
    },
}
GUIDELINE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["title", "permalink", "common", "roles", "sections"],
    "properties": {
        "title": _SINGLE_LINE_SCHEMA,
        "permalink": _SINGLE_LINE_SCHEMA,
        "common": _ID_LIST_SCHEMA,
        # Phase und Turn-Schlüssel stammen aus den Ablaufdaten.
        "roles": {
            "type": "object",
            "minProperties": 1,
            "propertyNames": _ROLE_NAME_SCHEMA,
            "additionalProperties": _ROLE_SCHEMA,
        },
        "sections": {
            "type": "array",
            "minItems": 1,
            "items": _SECTION_SCHEMA,
        },
    },
}
_VALIDATOR = Draft202012Validator(GUIDELINE_SCHEMA)

_TYPE_NAMES = {"string": "Text", "array": "Liste", "object": "Mapping"}


def parse_guideline_document(
    source: GuidelineSource, data: object
) -> GuidelineDocument:
    """Geparste YAML-Daten prüfen und normalisieren.

    Diagnosen nennen Feldpfade, nie Regeltexte oder ID-Werte.
    """
    problems = sorted(
        {_diagnosis(e) for e in _VALIDATOR.iter_errors(data)}
    )
    if not problems:
        problems = _reference_problems(data)
    if problems:
        raise GuidelineContractError(source.path, tuple(problems))
    return GuidelineDocument(
        source=source,
        title=data["title"],
        permalink=data["permalink"],
        sections=tuple((s["id"], s["text"]) for s in data["sections"]),
        page_classes={
            s["id"]: s["page_class"]
            for s in data["sections"]
            if "page_class" in s
        },
        common=tuple(data["common"]),
        roles={
            role: {kind: tuple(ids) for kind, ids in lists.items()}
            for role, lists in data["roles"].items()
        },
    )


def _diagnosis(error: ValidationError) -> str:
    if error.validator == "additionalProperties":
        unknown = sorted(
            set(error.instance) - set(error.schema["properties"]),
            key=str,
        )
        return "; ".join(
            f"{_field_path([*error.absolute_path, name])}: "
            "unbekanntes Feld"
            for name in unknown
        )
    return f"{_field_path(error.absolute_path)}: {_reason(error)}"


def _field_path(path) -> str:
    text = ""
    for part in path:
        text += f"[{part}]" if isinstance(part, int) else f".{part}"
    return text.lstrip(".") or "(Wurzel)"


def _reason(error: ValidationError) -> str:
    if error.validator == "type":
        return f"muss {_TYPE_NAMES[error.validator_value]} sein"
    if error.validator == "required":
        missing = [
            name
            for name in error.validator_value
            if name not in error.instance
        ]
        return f"Pflichtfeld {', '.join(missing)} fehlt"
    if error.validator == "additionalProperties":
        return "unbekanntes Feld"
    if error.schema is ID_SCHEMA:
        return "ungültige Abschnitts-ID (erlaubt: a-z, 0-9, -)"
    if error.schema is _PAGE_CLASS_SCHEMA:
        return "ungültige Seitenklasse (erlaubt: a-z, 0-9, -)"
    if error.schema is _ROLE_NAME_SCHEMA:
        return "ungültige Rollenkennung (erwartet: phase.turn)"
    if error.schema is _SINGLE_LINE_SCHEMA:
        return "muss nichtleerer einzeiliger Text sein"
    if error.validator in ("minLength", "minItems", "pattern"):
        return "darf nicht leer sein"
    return "ungültig"


_KRAMDOWN_LINE = re.compile(r"^[ \t]*\{:[^\n]*\}[ \t]*$", re.MULTILINE)
_HEADING_LINE = re.compile(r"#{1,6} +\S")


def _page_markup_problems(index: int, section: dict) -> list[str]:
    """Seitenmarkup gehört in ``page_class``, nicht in den Regeltext."""
    problems = []
    if _KRAMDOWN_LINE.search(section["text"]):
        problems.append(
            f"sections[{index}].text: Kramdown-Attribut im Regeltext "
            "(page_class verwenden)"
        )
    first_line = section["text"].split("\n", 1)[0]
    if "page_class" in section and not _HEADING_LINE.match(first_line):
        problems.append(
            f"sections[{index}].page_class: Eintrag ohne Überschrift"
        )
    return problems


def _reference_problems(data: dict) -> list[str]:
    """Benannte Zusatzprüfung: eindeutige IDs, bekannte Referenzen,
    kein Seitenmarkup im Regeltext."""
    problems = []
    known = set()
    for index, section in enumerate(data["sections"]):
        if section["id"] in known:
            problems.append(
                f"sections[{index}].id: doppelte Abschnitts-ID"
            )
        known.add(section["id"])
        problems += _page_markup_problems(index, section)
    references = [("common", data["common"])] + [
        (f"roles.{role}.{kind}", ids)
        for role, lists in data["roles"].items()
        for kind, ids in lists.items()
    ]
    for path, ids in references:
        problems += [
            f"{path}[{index}]: unbekannte Abschnitts-ID"
            for index, section_id in enumerate(ids)
            if section_id not in known
        ]
    return problems


def select_guidelines(
    documents: tuple[GuidelineDocument, ...],
    role: str,
) -> tuple[GuidelineSection, ...]:
    """Common und Abschnitte der Rolle in Quellenreihenfolge wählen.

    Rollen-common ersetzt das gemeinsame common der Quelle. Jede ID
    erscheint je Quelle einmal; ein leerer Eintrag trägt nichts bei.
    Fehlt der Eintrag einer Rolle, trägt die Quelle ebenfalls nichts
    bei; dass Turns mit Leitlinien einen Eintrag haben, prüft die
    Ladegrenze (validate_guideline_entries).
    """
    if not documents:
        return NoGuidelineSources()
    selected = []
    for document in documents:
        if role not in document.roles:
            continue
        part = document.roles[role]
        common = part.get("common", document.common)
        wanted = set(common) | set(part["sections"])
        selected += _sections_of(document, wanted)
    return tuple(selected)


def validate_guideline_roles(
    documents: tuple[GuidelineDocument, ...],
    roles: set[str],
    phases: tuple[str, ...],
) -> None:
    """Turns bekannter Phasen müssen im Ablauf deklariert sein."""
    known = set(phases) | {role.rpartition(".")[0] for role in roles}
    for document in documents:
        problems = tuple(
            f"roles.{role}: nicht deklarierter Turn"
            for role in document.roles
            if role.rpartition(".")[0] in known and role not in roles
        )
        if problems:
            raise GuidelineContractError(document.source.path, problems)


def validate_guideline_entries(
    documents: tuple[GuidelineDocument, ...],
    keys: set[str],
) -> None:
    """Jede Quelle braucht für jeden Turn mit Leitlinien einen Eintrag;
    ein ausdrücklich leerer Eintrag gilt als vorhanden."""
    for document in documents:
        problems = tuple(
            f"roles.{key}: Eintrag fehlt"
            for key in sorted(keys - set(document.roles))
        )
        if problems:
            raise GuidelineContractError(document.source.path, problems)


def _sections_of(
    document: GuidelineDocument, wanted: set[str]
) -> list[GuidelineSection]:
    return [
        GuidelineSection(str(document.source.path), section_id, text)
        for section_id, text in document.sections
        if section_id in wanted
    ]


def render_guideline_documents(
    documents: tuple[GuidelineDocument, ...],
) -> dict[PurePosixPath, str]:
    """Vollständige Markdown-Seiten je Zielpfad, alle Abschnitte."""
    return {
        document.source.document: _render_document(document)
        for document in documents if document.source.document
    }


def _render_document(document: GuidelineDocument) -> str:
    header = (
        "---\n"
        "layout: page\n"
        f"title: {document.title}\n"
        f"permalink: {document.permalink}\n"
        "---\n"
        f"<!-- Generiert aus {document.source.path} mit {GENERATOR}; "
        "Änderungen dort vornehmen. -->\n"
    )
    body = "\n\n".join(
        _page_entry(text, document.page_classes.get(section_id))
        for section_id, text in document.sections
    )
    return f"{header}\n{body}\n"


def _page_entry(text: str, page_class: str | None) -> str:
    """Eintrag für die Seite; die Klassenzeile folgt der Überschrift."""
    if page_class is None:
        return text
    heading, _, rest = text.partition("\n")
    return f"{heading}\n{{: .{page_class} }}" + (
        f"\n{rest}" if rest else ""
    )


def guideline_lines(
    guidelines: Sequence[GuidelineSection],
) -> list[str]:
    """Zeilen des gesonderten Kontextblocks nach allen Basisteilen;
    leer ohne Abschnitte. Regeltexte bleiben unverändert (Markdown,
    Zeilenumbrüche) und werden weder gekürzt noch zur Basis gezählt."""
    if isinstance(guidelines, NoGuidelineSources):
        return [
            "",
            "LEITLINIEN: keine (Repo deklariert keine Quellen)",
        ]
    if not guidelines:
        return []
    lines = ["", *lines_of(TEXTS, "guideline-intro")]
    for section in guidelines:
        lines += _section_entry(section)[1]
    return lines


def _section_entry(section: GuidelineSection) -> tuple[str, list[str]]:
    name = f"{one_line(section.source)}#{one_line(section.id)}"
    return name, ["", f"--- {name} ---", section.text]


def guideline_shares(
    guidelines: Sequence[GuidelineSection],
) -> tuple[int, list[tuple[str, int]]]:
    """Zeichen des Kontextblocks: Vorspann und je Abschnitt."""
    sections = [
        (name, sum(len(line) + 1 for line in lines))
        for name, lines in map(_section_entry, guidelines)
    ]
    total = len(render_guideline_block(guidelines))
    return total - sum(size for _, size in sections), sections


def render_guideline_block(
    guidelines: Sequence[GuidelineSection],
) -> str:
    """Der Kontextblock als Text (leer ohne Abschnitte)."""
    lines = guideline_lines(guidelines)
    return "\n".join(lines) + "\n" if lines else ""
