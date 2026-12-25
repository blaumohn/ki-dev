"""Muster in Antwortschemata: nur, was Python und ECMA-262 kennen.

Python prüft die Antwort, die Agenten-CLI übersetzt dasselbe Schema
aber mit regulären Ausdrücken nach ECMA-262 (u-Flag) und bricht bei
anderen Konstrukten den Aufruf ab.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping

from ki_dev.flow.contract import FlowError

Path = tuple[str, ...]

# Schlüsselwörter, deren Wert Teilschemata enthält. Alles andere
# (const, enum, default, examples, …) sind Werte, keine Schemata.
_SCHEMA = frozenset({
    "additionalProperties", "contains", "contentSchema", "else", "if",
    "items", "not", "propertyNames", "then", "unevaluatedItems",
    "unevaluatedProperties",
})
_SCHEMA_LIST = frozenset({"allOf", "anyOf", "oneOf", "prefixItems"})
_SCHEMA_MAP = frozenset({
    "$defs", "definitions", "dependencies", "dependentSchemas",
    "patternProperties", "properties",
})

# Python stellt sicher, dass Klammern und Quantoren zusammenpassen;
# der Zerleger trennt nur noch die Konstrukte. Escapes und Klassen
# stehen vorn, damit ihr Inhalt nicht als Syntax gilt.
_ESCAPE = r"""
    (?P<code_point> \\x[0-9A-Fa-f]{2} | \\u[0-9A-Fa-f]{4} )
  | (?P<back_reference> \\[1-9][0-9]?(?![0-9]) )
  | (?P<escape> \\(?:[0-9]+|.) )
"""
_ESCAPES = re.compile(_ESCAPE, re.VERBOSE | re.DOTALL)
_TOKENS = re.compile(_ESCAPE + r"""
  | (?P<leading_bracket> \[\^?\] )
  | (?P<char_class> \[(?:\\.|[^\]\\])+\] )
  | (?P<look_around> \(\?<?[=!] )
  | (?P<group> \(\?: | \((?!\?) )
  | (?P<extension> \(\?P?. )
  | (?P<close> \) )
  | (?P<possessive> (?:[*+?]|\{[0-9]+(?:,[0-9]*)?\})\+ )
  | (?P<quantifier> (?:[*+?]|\{[0-9]+(?:,[0-9]*)?\})\?? )
  | (?P<lone_bracket> \{,[0-9]*\} | [{}\]] )
  | (?P<literal> . )
""", re.VERBOSE | re.DOTALL)
_PYTHON_ONLY = frozenset({
    "leading_bracket", "extension", "possessive", "lone_bracket",
})
_ESCAPED = frozenset(r"dDwWsSbBfnrtv0^$\.*+?()[]{}|/")
_ESCAPED_IN_CLASS = _ESCAPED | {"-"}


def check_patterns(schema: object, where: str) -> None:
    """Jedes Muster des Schemas muss auch in ECMA-262 gelten."""
    for path, pattern in schema_patterns(schema):
        label = f"{where}: {'.'.join(path)}"
        try:
            re.compile(pattern)
        except re.error as exc:
            raise FlowError(
                f"{label}: kein gültiger regulärer Ausdruck"
            ) from exc
        construct = python_only_construct(pattern)
        if construct is not None:
            raise FlowError(
                f"{label}: {construct} ist in ECMA-262 (u-Flag) "
                "nicht zulässig"
            )


def schema_patterns(
    schema: object, path: Path = ()
) -> Iterator[tuple[Path, str]]:
    """Pfad und Muster je ``pattern`` und je Schlüssel unter
    ``patternProperties``, auch in Teilschemata."""
    if not isinstance(schema, Mapping):
        return
    if "pattern" in schema:
        yield (*path, "pattern"), schema["pattern"]
    for pattern in schema.get("patternProperties", {}):
        yield (*path, "patternProperties", pattern), pattern
    for step, child in _subschemas(schema):
        yield from schema_patterns(child, (*path, *step))


def _subschemas(
    schema: Mapping[str, object]
) -> Iterator[tuple[Path, object]]:
    for key, value in schema.items():
        if key in _SCHEMA:
            yield (key,), value
        elif key in _SCHEMA_LIST:
            for index, child in enumerate(value):
                yield (key, str(index)), child
        elif key in _SCHEMA_MAP:
            for name, child in value.items():
                yield (key, name), child


def python_only_construct(pattern: str) -> str | None:
    """Erstes Konstrukt eines in Python gültigen Musters, das ECMA-262
    mit u-Flag nicht kennt."""
    open_groups: list[str] = []
    closed = None
    for token in _TOKENS.finditer(pattern):
        kind, text = token.lastgroup, token.group()
        if kind in _PYTHON_ONLY:
            return text
        if kind == "escape" and text[1:] not in _ESCAPED:
            return text
        if kind == "char_class":
            construct = _python_only_in_class(text)
            if construct is not None:
                return construct
        if kind == "quantifier" and closed == "look_around":
            return f"{text} nach Vorausschau oder Rückschau"
        if kind in {"group", "look_around"}:
            open_groups.append(kind)
        closed = open_groups.pop() if kind == "close" else None
    return None


def _python_only_in_class(text: str) -> str | None:
    """In einer Klasse liest Python ``\\1`` als Oktalzahl; ECMA-262
    kennt dort weder Oktalzahlen noch Rückverweise."""
    for token in _ESCAPES.finditer(text):
        escape = token.group()
        if token.lastgroup == "back_reference" or (
            token.lastgroup == "escape"
            and escape[1:] not in _ESCAPED_IN_CLASS
        ):
            return escape
    return None
