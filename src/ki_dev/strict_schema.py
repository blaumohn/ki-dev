"""JSON-Schema-Prüfer mit strengen ganzen Zahlen.

Draft 2020-12 zählt auch ``1.0`` und ``4e9`` als ``integer``. Die
Python-Verträge hinter den Schemata (Zähler, Listenindizes, Messwerte,
Rollengrenzen) verlangen dagegen ``int``: Ein float bräche erst beim
Gebrauch. ``number`` nimmt weiterhin ``1`` und ``1.0`` an.

Der ganze Baum wird als Draft 2020-12 geprüft, auch Teilschemata mit
eigenem ``$schema``.
"""

from __future__ import annotations

from typing import Any

from jsonschema import Draft202012Validator, validators

StrictValidator = validators.extend(
    Draft202012Validator,
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine(
        "integer", lambda _checker, value: type(value) is int
    ),
)
_evolve_by_schema = StrictValidator.evolve


def _evolve_strict(self: Any, **changes: Any) -> Any:
    """Prüfer für ein betretenes Teilschema, immer mit dieser Klasse.

    jsonschema wählt die Klasse nach ``$schema`` neu und verlöre dabei
    die strengen ganzen Zahlen; die Wahl sieht daher eine Kopie ohne
    diesen Schlüssel."""
    schema = changes.get("schema", self.schema)
    if isinstance(schema, dict) and "$schema" in schema:
        changes["schema"] = {
            key: value for key, value in schema.items()
            if key != "$schema"
        }
    return _evolve_by_schema(self, **changes)


# Zuweisung statt Unterklasse: jsonschema rät vom Ableiten der
# Prüferklassen ab (``DeprecationWarning``).
StrictValidator.evolve = _evolve_strict
