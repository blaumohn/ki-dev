"""Leitlinien als Daten: Vertrag, feste Auswahl je Rolle, Rendering.

Reiner Kern ohne Dateizugriff. Lesen und YAML-Parsing liegen in
``guidelines_source``; dieses Modul erhält bereits geparste
Daten und prüft sie gegen den Vertrag (Draft202012Validator plus
benannte Referenzprüfung).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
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
    """YAML-Quelle und die daraus erzeugte Markdown-Seite."""

    path: PurePosixPath
    document: PurePosixPath


# Feste Reihenfolge: Architektur/Programmierung, Technik, Arbeitsregeln.
GUIDELINE_SOURCES = (
    GuidelineSource(
        PurePosixPath("docs/policies/programmierleitlinie.de.yaml"),
        PurePosixPath("docs/programmierleitlinie.de.md"),
    ),
    GuidelineSource(
        PurePosixPath("docs/policies/technikleitlinie.de.yaml"),
        PurePosixPath("docs/technikleitlinie.de.md"),
    ),
    GuidelineSource(
        PurePosixPath("docs/policies/arbeitsregeln.de.yaml"),
        PurePosixPath("docs/arbeitsregeln.de.md"),
    ),
)

GENERATOR = "scripts/render-guidelines.py"


@dataclass(frozen=True)
class GuidelineSection:
    """Ein ausgewählter Abschnitt samt Quellenkennzeichnung."""

    source: str
    id: str
    text: str


@dataclass(frozen=True)
class GuidelineDocument:
    """Vertragsgemäß geprüfte Leitlinie aus einer YAML-Quelle."""

    source: GuidelineSource
    title: str
    permalink: str
    sections: tuple[tuple[str, str], ...]
    common: tuple[str, ...]
    roles: dict[str, dict[str, tuple[str, ...]]]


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
_ID_SCHEMA = {"type": "string", "pattern": r"^[a-z0-9][a-z0-9-]*$"}
_ID_LIST_SCHEMA = {"type": "array", "items": _ID_SCHEMA}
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
    "properties": {"id": _ID_SCHEMA, "text": NONEMPTY_TEXT_SCHEMA},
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
    if error.schema is _ID_SCHEMA:
        return "ungültige Abschnitts-ID (erlaubt: a-z, 0-9, -)"
    if error.schema is _ROLE_NAME_SCHEMA:
        return "ungültige Rollenkennung (erwartet: phase.turn)"
    if error.schema is _SINGLE_LINE_SCHEMA:
        return "muss nichtleerer einzeiliger Text sein"
    if error.validator in ("minLength", "minItems", "pattern"):
        return "darf nicht leer sein"
    return "ungültig"


def _reference_problems(data: dict) -> list[str]:
    """Benannte Zusatzprüfung: eindeutige IDs, bekannte Referenzen."""
    problems = []
    known = set()
    for index, section in enumerate(data["sections"]):
        if section["id"] in known:
            problems.append(
                f"sections[{index}].id: doppelte Abschnitts-ID"
            )
        known.add(section["id"])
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
    erscheint je Quelle einmal; eine Quelle ohne Rolle trägt nichts
    bei. Welche Turns ein Ablauf deklariert, prüft die Ladegrenze.
    """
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


def select_common_guidelines(
    documents: tuple[GuidelineDocument, ...],
) -> tuple[GuidelineSection, ...]:
    """Nur ``common`` je Quelle, für Sitzungen ohne Schritt (lokal).
    Reihenfolge und Einmaligkeit wie ``select_guidelines``."""
    selected = []
    for document in documents:
        selected += _sections_of(document, set(document.common))
    return tuple(selected)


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
        for document in documents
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
    body = "\n\n".join(text for _, text in document.sections)
    return f"{header}\n{body}\n"


def guideline_lines(
    guidelines: Sequence[GuidelineSection],
) -> list[str]:
    """Zeilen des gesonderten Kontextblocks nach allen Basisteilen;
    leer ohne Abschnitte. Regeltexte bleiben unverändert (Markdown,
    Zeilenumbrüche) und werden weder gekürzt noch zur Basis gezählt."""
    if not guidelines:
        return []
    lines = ["", *lines_of(TEXTS, "guideline-intro")]
    for section in guidelines:
        lines += [
            "",
            f"--- {one_line(section.source)}#"
            f"{one_line(section.id)} ---",
            section.text,
        ]
    return lines


def render_guideline_block(
    guidelines: Sequence[GuidelineSection],
) -> str:
    """Der Kontextblock als Text (leer ohne Abschnitte)."""
    lines = guideline_lines(guidelines)
    return "\n".join(lines) + "\n" if lines else ""
