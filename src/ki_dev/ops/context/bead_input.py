"""Bead-Eingabe der Übergaben: Typ, formale Prüfung, Abnahmekriterien
mit Referenz.

Welche Felder eine Übergabe braucht, sagt der Ablauf (``require`` am
Zustand); die Prüfung kennt keine Phase. Rendering und Ablauf liegen
bei den Aufrufern.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from functools import cache

from jsonschema import Draft202012Validator

from ki_dev.flow.templates import render
from ki_dev.ops.context.contract import NONEMPTY_TEXT_SCHEMA, TEXTS
from ki_dev.review_decision import (
    ReviewContractError,
    criteria_form_problems,
    criterion_refs,
    split_acceptance_criteria,
)


@dataclass(frozen=True)
class GuidelineLevel:
    """Leitlinienauswahl eines Beads je Quelle: ``choice`` bildet den
    YAML-Pfad der Quelle auf ``(add, remove)`` ab."""

    bead_id: str
    choice: Mapping[str, tuple[tuple[str, ...], tuple[str, ...]]]


@dataclass(frozen=True)
class BeadInput:
    """Normalisierte Bead-Rohwerte; Typen prüft validate_bead_input."""

    id: object = None
    title: object = None
    description: object = None
    design: object = None
    acceptance_criteria: object = None
    source_refs: object = None
    model_tier: object = None
    parent_context: tuple[tuple[str, str], ...] = ()
    """Je Eltern-Vorgang (Wurzel → nah) ID und Abschnitt; der Leser
    lehnt Eltern ohne Abschnitt ab."""
    parent_ids: tuple[str, ...] = ()
    guideline_levels: tuple[GuidelineLevel, ...] = ()


class BeadInputInvalidError(ValueError):
    """Bead erfüllt die formalen Pflichtfelder des Schritts nicht."""

    def __init__(self, problems: tuple[str, ...]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


# Gemeinsame Schema-Bausteine (Technikleitlinie: Draft202012Validator,
# einmal je Regel definiert und wiederverwendet). metadata/handoff
# bleiben rein deklarativ: source_refs ist eine nichtleere Liste
# nichtleerer Texte, unabhängig vom internen BeadInput-Feldnamen.
_SOURCE_REFS_SCHEMA = {
    "type": "array",
    "minItems": 1,
    "items": NONEMPTY_TEXT_SCHEMA,
}

_BASE_PROPERTIES = {
    "id": NONEMPTY_TEXT_SCHEMA,
    "title": NONEMPTY_TEXT_SCHEMA,
    "description": NONEMPTY_TEXT_SCHEMA,
}
_BASE_REQUIRED = ("id", "title", "description")

# Verlangbare Bead-Felder und ihr Schema, getrennt nach Ort: im Bead
# selbst oder unter ``metadata.handoff`` (Reihenfolge der Ausgabe).
_BEAD_SCHEMAS = {
    "design": NONEMPTY_TEXT_SCHEMA,
    "acceptance_criteria": NONEMPTY_TEXT_SCHEMA,
}
_HANDOFF_SCHEMAS = {
    "source_refs": _SOURCE_REFS_SCHEMA,
    "model_tier": NONEMPTY_TEXT_SCHEMA,
}
REQUIRABLE = frozenset({*_BEAD_SCHEMAS, *_HANDOFF_SCHEMAS})
"""Bead-Felder, die ein Ablauf je Übergabe verlangen kann
(``require`` am Zustand)."""


@cache
def _issue_schema(
    require: frozenset[str], model_tiers: tuple[str, ...]
) -> dict:
    properties = dict(_BASE_PROPERTIES)
    required = list(_BASE_REQUIRED)
    for name in sorted(require & _BEAD_SCHEMAS.keys()):
        properties[name] = _BEAD_SCHEMAS[name]
        required.append(name)
    if keys := require & _HANDOFF_SCHEMAS.keys():
        properties["metadata"] = _metadata_schema(keys, model_tiers)
        required.append("metadata")
    return {
        "type": "object",
        "required": required,
        "properties": properties,
    }


def _metadata_schema(
    keys: frozenset[str], model_tiers: tuple[str, ...]
) -> dict:
    """Ein Schema für alle verlangten Schlüssel unter
    ``metadata.handoff``; ``model_tiers`` begrenzt ``model_tier``."""
    schemas = dict(_HANDOFF_SCHEMAS)
    if model_tiers:
        schemas["model_tier"] = {
            **schemas["model_tier"], "enum": list(model_tiers),
        }
    handoff = {
        "type": "object",
        "required": sorted(keys),
        "properties": {key: schemas[key] for key in sorted(keys)},
    }
    return {
        "type": "object",
        "required": ["handoff"],
        "properties": {"handoff": handoff},
    }


# Reihenfolge der Feldpfade in der Ausgabe, unabhängig von der
# (undefinierten) Reihenfolge, in der Draft202012Validator Fehler über
# mehrere properties hinweg liefert. Geschlüsselt über das erste
# Pfadsegment der rohen jsonschema-Fehlerpfade (vor dem Formatieren).
_FIELD_RANK = {
    "id": 0,
    "title": 1,
    "description": 2,
    "metadata": 3,
    "acceptance_criteria": 4,
    "design": 5,
}


def validate_bead_input(
    issue: BeadInput,
    require: Iterable[str] = (),
    *,
    criteria: bool = False,
    model_tiers: Collection[str] = (),
) -> tuple[str, ...]:
    """Formale Lücken als Feldpfade; leer heißt vollständig.

    ``require`` nennt die Bead-Felder, die der Ablauf für diese
    Übergabe verlangt (:data:`REQUIRABLE`); ``criteria`` prüft
    zusätzlich die Zerlegung der Abnahmekriterien (Übergabe mit dem
    Baustein ``criteria``); ``model_tiers`` sind die zulässigen
    Modellstufen des Ablaufs (``Flow.model_tiers``)."""
    require = frozenset(require)
    unknown = sorted(require - REQUIRABLE)
    if unknown:
        raise ValueError(f"require: unbekannt {', '.join(unknown)}")
    schema = _issue_schema(require, tuple(model_tiers))
    validator = Draft202012Validator(schema)
    paths = {
        tuple(error.absolute_path)
        for error in validator.iter_errors(_issue_payload(issue))
    }
    ordered = sorted(paths, key=_path_sort_key)
    problems = tuple(_field_path(path) for path in ordered)
    if not problems and criteria:
        problems = _criterion_problems(issue)
    return problems


def _criterion_problems(issue: BeadInput) -> tuple[str, ...]:
    """AC-Zerlegung der Umsetzungs-Review vor jedem Vorlauf
    prüfen (Übergabe und Antwort des Reviews teilen diese
    Grenze)."""
    try:
        split_acceptance_criteria(str(issue.acceptance_criteria))
    except ReviewContractError as exc:
        return (str(exc),)
    return ()


def criteria_form(
    issue: BeadInput, markers: Collection[str]
) -> tuple[str, ...]:
    """Form der Kriterien für einen Auftrag, der sie verlangt
    (``Flow.criteria_markers``), als formale Lücken."""
    try:
        return criteria_form_problems(
            str(issue.acceptance_criteria), markers
        )
    except ReviewContractError as exc:
        return (str(exc),)


def _issue_payload(issue: BeadInput) -> dict:
    """BeadInput als Schema-Instanz; nur zur Validierung gebildet."""
    return {
        "id": issue.id,
        "title": issue.title,
        "description": issue.description,
        "acceptance_criteria": issue.acceptance_criteria,
        "design": issue.design,
        "metadata": {
            "handoff": {
                "source_refs": issue.source_refs,
                "model_tier": issue.model_tier,
            }
        },
    }


def _path_sort_key(path: tuple) -> tuple[int, int, int]:
    """Sortiert die rohen jsonschema-Pfade vor dem Formatieren:
    zuerst nach Feld (Reihenfolge wie im bisherigen Vertrag), unter
    ``metadata.handoff`` nach Schlüssel, in Listen nach Index."""
    key = list(_HANDOFF_SCHEMAS).index(path[2]) if len(path) > 2 else -1
    index = path[3] if len(path) > 3 else -1
    return (_FIELD_RANK[path[0]], key, index)


def _field_path(path: tuple) -> str:
    """jsonschema-Fehlerpfad in den Feldpfad übersetzen."""
    if len(path) < 3:
        return str(path[0])
    name = ".".join(path[:3])
    return name if len(path) == 3 else f"{name}[{path[3]}]"


def criterion_line(issue: BeadInput) -> str:
    """Nur die Referenzen; den Text liest der Reviewer im Bead."""
    refs = ", ".join(ref for ref, _ in criteria_with_refs(issue))
    return render(TEXTS, "criterion-line", refs=refs)


def criteria_with_refs(issue: BeadInput) -> list[tuple[str, str]]:
    """Abnahmekriterien des Beads mit Referenz; ungültige Nummerierung
    ist ein formaler Mangel (Exit 2), kein stiller Ersatz."""
    text = str(issue.acceptance_criteria)
    try:
        criteria = split_acceptance_criteria(text)
    except ReviewContractError as exc:
        raise BeadInputInvalidError((str(exc),)) from exc
    return list(zip(criterion_refs(criteria), criteria, strict=True))
