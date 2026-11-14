"""Prüfung der Objektregeln für Codex-strict-Antwortschemata."""

from collections.abc import Mapping


def strict_violations(schema: Mapping[str, object]) -> list[str]:
    """Pfade aller Objekte ohne vollständiges ``required`` oder
    ``additionalProperties: false``; jedes Objekt höchstens einmal.

    Nur Schema-Schlüssel werden verfolgt, keine Nutzdaten wie ``enum``
    oder ``const``. Referenzen werden über ihre Definitionen geprüft.
    """
    violations: list[str] = []

    def visit(node: object, path: str) -> None:
        if not isinstance(node, Mapping):
            return
        types = node.get("type", [])
        properties = node.get("properties", {})
        if (
            types == "object"
            or isinstance(types, list) and "object" in types
            or "properties" in node
        ):
            required = node.get("required")
            if (
                not isinstance(required, list)
                or set(required) != set(properties)
                or node.get("additionalProperties") is not False
            ):
                violations.append(path)
        for key in (
            "properties", "patternProperties", "$defs", "definitions",
            "dependentSchemas",
        ):
            children = node.get(key, {})
            if isinstance(children, Mapping):
                for name, child in children.items():
                    visit(child, f"{path}.{key}.{name}")
        for key in ("allOf", "anyOf", "oneOf", "prefixItems"):
            for index, child in enumerate(node.get(key, [])):
                visit(child, f"{path}.{key}[{index}]")
        for key in (
            "items", "contains", "additionalProperties",
            "unevaluatedProperties", "unevaluatedItems",
            "propertyNames", "not", "if", "then", "else",
        ):
            visit(node.get(key), f"{path}.{key}")

    visit(schema, "$")
    return violations
