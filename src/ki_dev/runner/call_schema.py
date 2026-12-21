"""Antwortschema, das beim Aufruf eines Zustands verschickt wird.

Zustände derselben Rolle setzen eine Sitzung fort, auch über Phasen
hinweg. Baut die CLI aus dem Schema ein Werkzeug, verfällt der Cache
der Sitzung, sobald sich dessen Text ändert. Deshalb erhalten diese
Zustände ein gemeinsames Schema. Die Antworten prüfen die Ops weiter
je Zustand.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy

from ki_dev.flow.binding import EVENT
from ki_dev.flow.model import Flow
from ki_dev.runner.schema_join import joinable, joined


def call_schema(
    flow: Flow,
    output_schemas: Mapping[str, Mapping[str, object]],
    state: str,
    *,
    join_fields: bool = False,
) -> Mapping[str, object] | None:
    """Schema für den Aufruf in ``state`` (``None``: keines). Ohne
    Partner ist es das eigene Schema des Zustands. ``join_fields``
    verbindet auch verschiedene Antwortfelder; lässt ein Mitglied der
    Gruppe das nicht zu, gilt die Regel ohne ``join_fields``."""
    own = output_schemas.get(state)
    group = [
        output_schemas[member]
        for member in _group(flow, output_schemas, state)
    ]
    if join_fields and len(group) > 1 and joinable(group):
        return joined(group)
    partners = [
        schema for schema in group if _compatible([own, schema])
    ]
    return _merged(partners) if len(partners) > 1 else own


def role_of(flow: Flow, state: str) -> str | None:
    """Rolle der Übergabe in ``state`` (``None``: keine Rolle, etwa
    eine Entscheidung des Menschen)."""
    for operation in flow.state(state).operations:
        if operation.turn is not None:
            return operation.role
    return None


def starts_fresh(flow: Flow, state: str) -> bool:
    """Die Übergabe in ``state`` hat je Aufruf eine eigene Sitzung."""
    return any(
        operation.turn is not None and operation.session == "fresh"
        for operation in flow.state(state).operations
    )


def _group(
    flow: Flow,
    output_schemas: Mapping[str, Mapping[str, object]],
    state: str,
) -> list[str]:
    """Zustände mit Schema, die die Sitzung der Rolle mit ``state``
    teilen, in der Reihenfolge des Ablaufs; leer, wenn ``state`` zu
    keiner Gruppe gehören kann."""
    if state not in output_schemas:
        return []
    role = _session_role(flow, state)
    if role is None:
        return []
    return [
        member
        for member in flow.states
        if member in output_schemas
        and _session_role(flow, member) == role
    ]


def _session_role(flow: Flow, state: str) -> str | None:
    """Rolle, deren Sitzung ``state`` fortsetzt."""
    return None if starts_fresh(flow, state) else role_of(flow, state)


def _compatible(schemas: list[Mapping[str, object]]) -> bool:
    """Alle nennen ihre Ereignisse und unterscheiden sich sonst nur in
    den Werten von ``maxLength``."""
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
