"""Antwortschema, das beim Aufruf eines Zustands verschickt wird.

Zustände derselben Rolle in derselben Phase setzen eine Sitzung fort.
Die CLI baut aus dem Schema ein Werkzeug; ändert sich dessen Text,
verfällt der Cache der Sitzung. Deshalb erhalten diese Zustände ein
gemeinsames Schema. Die Antworten prüfen die Ops weiter je Zustand.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy

from ki_dev.flow.binding import EVENT
from ki_dev.flow.model import Flow


def call_schema(
    flow: Flow,
    output_schemas: Mapping[str, Mapping[str, object]],
    state: str,
) -> Mapping[str, object] | None:
    """Schema für den Aufruf in ``state`` (``None``: keines). Ohne
    Partner in der Gruppe oder bei unvereinbaren Schemata ist es das
    eigene Schema des Zustands."""
    group = _group(flow, output_schemas, state)
    if len(group) < 2:
        return output_schemas.get(state)
    schemas = [output_schemas[member] for member in group]
    if not _compatible(schemas):
        return output_schemas.get(state)
    return _merged(schemas)


def role_of(flow: Flow, state: str) -> str | None:
    """Rolle der Übergabe in ``state`` (``None``: keine Rolle, etwa
    eine Entscheidung des Menschen)."""
    for operation in flow.state(state).operations:
        if operation.turn is not None:
            return operation.role
    return None


def _group(
    flow: Flow,
    output_schemas: Mapping[str, Mapping[str, object]],
    state: str,
) -> list[str]:
    """Zustände mit Schema, die Rolle und Phase mit ``state`` teilen,
    in der Reihenfolge des Ablaufs; leer, wenn ``state`` zu keiner
    Gruppe gehören kann."""
    key = _group_key(flow, state)
    if key is None or state not in output_schemas:
        return []
    return [
        member
        for member in flow.states
        if member in output_schemas and _group_key(flow, member) == key
    ]


def _group_key(flow: Flow, state: str) -> tuple[str, str] | None:
    role = role_of(flow, state)
    phase = state.partition(".")[0]
    if role is None or phase not in flow.phases:
        return None
    return role, phase


def _compatible(schemas: list[Mapping[str, object]]) -> bool:
    """Alle nennen ihre Ereignisse und unterscheiden sich sonst nur in
    den Werten von ``maxLength``. Andere Antwortfelder ließen sich nur
    mit ``allOf``/``anyOf`` auf oberster Ebene verbinden, das die CLIs
    ablehnen."""
    if any(_events(schema) is None for schema in schemas):
        return False
    first, *others = map(_shared_part, schemas)
    return all(other == first for other in others)


def _events(schema: Mapping[str, object]) -> list[str] | None:
    event = schema.get("properties", {}).get(EVENT)
    if not isinstance(event, Mapping):
        return None
    return event.get("enum")


def _shared_part(schema: Mapping[str, object]) -> dict:
    """Kopie ohne die Werte, die zusammengeführt werden. Der Schlüssel
    ``maxLength`` bleibt: Eine fehlende Grenze ist ein Unterschied."""
    shared = deepcopy(dict(schema))
    del shared["properties"][EVENT]["enum"]
    for field in shared["properties"].values():
        if _has_limit(field):
            field["maxLength"] = None
    return shared


def _has_limit(field: object) -> bool:
    """JSON Schema erlaubt als Feld auch ``true`` oder ``false``; ein
    solches Feld hat keine Grenze."""
    return isinstance(field, Mapping) and "maxLength" in field


def _merged(schemas: list[Mapping[str, object]]) -> dict:
    """Das erste Schema mit der Vereinigung der Ereignisse und je Feld
    der größten Länge; die Reihenfolge der Schlüssel bleibt seine."""
    merged = deepcopy(dict(schemas[0]))
    properties = merged["properties"]
    properties[EVENT]["enum"] = sorted(
        {event for schema in schemas for event in _events(schema)}
    )
    for name, field in properties.items():
        if _has_limit(field):
            field["maxLength"] = max(
                schema["properties"][name]["maxLength"]
                for schema in schemas
            )
    return merged
