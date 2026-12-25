"""Bead-Eingabe der Übergaben: Typ, formale Prüfung, Abnahmekriterien
mit Referenz.

Welche Felder eine Übergabe braucht, sagt der Ablauf (``require`` am
Zustand); die Prüfung kennt keine Phase. Rendering und Ablauf liegen
bei den Aufrufern.
"""

from __future__ import annotations

import json
import re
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
    """Bead erfüllt die formalen Pflichtfelder des Schritts nicht.

    ``problems`` sind die Feldpfade und Befunde. Mit ``bead_id`` nennt
    der Text den Vorgang und je Feldpfad den bd-Befehl zur Abhilfe;
    ``model_tiers`` sind die zulässigen Modellstufen des Ablaufs für
    das Beispiel. Die Abhilfe nennt nie Feldwerte des Vorgangs."""

    def __init__(
        self,
        problems: tuple[str, ...],
        bead_id: object = None,
        model_tiers: Collection[str] = (),
    ) -> None:
        super().__init__(_message(problems, bead_id, model_tiers))
        self.problems = problems


def _message(
    problems: tuple[str, ...],
    bead_id: object,
    model_tiers: Collection[str],
) -> str:
    """Ohne brauchbare ID (auch sie ist ein geprüfter Rohwert) gibt es
    keinen bd-Befehl; dann bleiben die Befunde allein."""
    if not isinstance(bead_id, str) or not bead_id.strip():
        return "; ".join(problems)
    texts = (
        _with_remedy(problem, bead_id, model_tiers)
        for problem in problems
    )
    return f"Vorgang {bead_id}: " + "; ".join(texts)


def _with_remedy(
    problem: str, bead_id: str, model_tiers: Collection[str]
) -> str:
    """Reiner Feldpfad mit Abhilfe; andere Befunde unverändert."""
    if option := _BEAD_OPTIONS.get(problem):
        return (
            f"{problem} fehlt oder ist leer. "
            f"Abhilfe: bd update {bead_id} {option}=TEXT"
        )
    match = _HANDOFF_PATH.fullmatch(problem)
    if match is None or match[1] not in _HANDOFF_EXAMPLES:
        return problem
    example = _handoff_example(match[1], model_tiers)
    return (
        f"{problem} fehlt oder ist ungültig. "
        f"Abhilfe: bd update {bead_id} --metadata '{example}' "
        "(Beispiel; ersetzt handoff ganz, vorhandene Einträge "
        "darin mitgeben)"
    )


def _handoff_example(key: str, model_tiers: Collection[str]) -> str:
    value = _HANDOFF_EXAMPLES[key]
    if key == "model_tier" and model_tiers:
        value = next(iter(model_tiers))
    return json.dumps({"handoff": {key: value}}, ensure_ascii=False)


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

# Abhilfe je Feld: Option von ``bd update`` für Felder im Bead,
# gültiger Beispielwert für Schlüssel unter ``metadata.handoff``.
_BEAD_OPTIONS = {
    "title": "--title",
    "description": "--description",
    "design": "--design",
    "acceptance_criteria": "--acceptance",
}
_HANDOFF_EXAMPLES = {
    "source_refs": ["docs/DATEI.md#L1-L20"],
    "model_tier": "mittel",
}
_HANDOFF_PATH = re.compile(r"metadata\.handoff\.(\w+)(?:\[\d+\])?")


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
        raise BeadInputInvalidError((str(exc),), issue.id) from exc
    return list(zip(criterion_refs(criteria), criteria, strict=True))
