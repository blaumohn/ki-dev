"""Ein Antwortschema aus mehreren, je Feld zusammengeführt.

Was eines der Schemata annimmt, nimmt auch das gemeinsame an. Auf
oberster Ebene kommt kein ``anyOf``, ``oneOf`` oder ``allOf`` hinzu,
weil die Schnittstelle das ablehnt; verschiedene Varianten eines Feldes
stehen als ``anyOf`` am Feld.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator, Mapping, Sequence
from copy import deepcopy

Schema = Mapping[str, object]

DEFINITIONS = ("$defs", "definitions")
_LOCAL_REFS = tuple(f"#/{name}/" for name in DEFINITIONS)


def joinable(schemas: Sequence[Schema]) -> bool:
    """Jedes Schema beschreibt ein Objekt mit genau seinen
    ``properties``, Verweise zeigen nur auf Definitionen, und
    gleichnamige Definitionen haben denselben Inhalt."""
    return all(map(_has_closed_fields, schemas)) and all(
        len(_distinct(variants)) == 1
        for name in DEFINITIONS
        for variants in _by_name(schemas, name).values()
    )


def joined(schemas: Sequence[Schema]) -> dict:
    """Gemeinsames Schema; setzt :func:`joinable` voraus. Schlüssel
    und Felder stehen in der Reihenfolge ihres ersten Vorkommens."""
    result = {}
    for key in dict.fromkeys(key for s in schemas for key in s):
        if key == "properties":
            result[key] = {
                name: _joined_field(variants)
                for name, variants in _by_name(schemas, key).items()
            }
        elif key == "required":
            result[key] = _required_by_all(schemas)
        elif key in DEFINITIONS:
            result[key] = {
                name: variants[0]
                for name, variants in _by_name(schemas, key).items()
            }
        elif _same_everywhere(schemas, key):
            result[key] = schemas[0][key]
    return deepcopy(result)


def _has_closed_fields(schema: Schema) -> bool:
    return (
        schema.get("type") == "object"
        and schema.get("additionalProperties") is False
        and "patternProperties" not in schema
        and all(ref.startswith(_LOCAL_REFS) for ref in _refs(schema))
    )


def _refs(value: object) -> Iterator[str]:
    """Ziele aller Verweise, auch in verschachtelten Schemata."""
    if isinstance(value, Mapping):
        for key, item in value.items():
            if key in ("$ref", "$dynamicRef") and isinstance(item, str):
                yield item
            else:
                yield from _refs(item)
    elif isinstance(value, list):
        for item in value:
            yield from _refs(item)


def _by_name(schemas: Iterable[Schema], key: str) -> dict[str, list]:
    """Einträge unter ``key`` je Name, aus allen Schemata."""
    entries: dict[str, list] = {}
    for schema in schemas:
        for name, entry in schema.get(key, {}).items():
            entries.setdefault(name, []).append(entry)
    return entries


def _joined_field(variants: Sequence[object]) -> object:
    distinct = _distinct(variants)
    if len(distinct) == 1:
        return distinct[0]
    if _differ_only_in(distinct, "maxLength"):
        limit = max(variant["maxLength"] for variant in distinct)
        return {**distinct[0], "maxLength": limit}
    if _differ_only_in(distinct, "enum"):
        values = _distinct(
            value for variant in distinct for value in variant["enum"]
        )
        return {**distinct[0], "enum": sorted(values, key=_sort_key)}
    return {"anyOf": distinct}


def _differ_only_in(variants: Sequence[object], key: str) -> bool:
    """Alle Varianten tragen ``key`` und sind sonst gleich; ein
    fehlender Schlüssel ist ein weiterer Unterschied."""
    if not all(isinstance(v, Mapping) and key in v for v in variants):
        return False
    return len(_distinct({**v, key: None} for v in variants)) == 1


def _required_by_all(schemas: Sequence[Schema]) -> list[str]:
    first, *others = (schema.get("required", []) for schema in schemas)
    return [
        name for name in first if all(name in other for other in others)
    ]


def _same_everywhere(schemas: Sequence[Schema], key: str) -> bool:
    return all(key in schema for schema in schemas) and (
        len(_distinct(schema[key] for schema in schemas)) == 1
    )


def _distinct(values: Iterable[object]) -> list:
    """Verschiedene Werte in der Reihenfolge ihres ersten Vorkommens."""
    found: dict[str, object] = {}
    for value in values:
        found.setdefault(_canonical(value), value)
    return list(found.values())


def _canonical(value: object) -> str:
    """Vergleichstext; anders als ``==`` trennt er ``true`` von 1."""
    return json.dumps(value, sort_keys=True)


def _sort_key(value: object) -> tuple[bool, str]:
    """Texte in ihrer Ordnung, danach die übrigen Werte."""
    if isinstance(value, str):
        return False, value
    return True, _canonical(value)
