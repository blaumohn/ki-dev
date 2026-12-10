"""Repo-Parameter der Leitlinien: TOML lesen, Vertrag prüfen."""

import re
import tomllib
from pathlib import Path, PurePosixPath

from jsonschema import Draft202012Validator, ValidationError

from ki_dev.ops.context.guidelines import GuidelineSource
from ki_dev.shipped_ref import SHIPPED_PREFIX

CONFIG_FILE = Path(".ki-dev/config.toml")
EXAMPLE = '[guidelines]\nsources = []'
_PATH_SCHEMA = {"type": "string", "minLength": 1, "pattern": r"\S"}
_PATH_SOURCE_SCHEMA = {
    "type": "object",
    "required": ["yaml", "document"],
    "additionalProperties": False,
    "properties": {"yaml": _PATH_SCHEMA, "document": _PATH_SCHEMA},
}
# Von ki-dev ausgeliefert, ohne Seite im Repo; welche Namen es gibt,
# prüft das Laden der Quelle.
_SHIPPED_SOURCE_SCHEMA = {
    "type": "object",
    "required": ["shipped"],
    "additionalProperties": False,
    "properties": {
        "shipped": {
            "type": "string",
            "pattern": rf"^{re.escape(SHIPPED_PREFIX)}[a-z_]+$",
        },
    },
}
_SOURCE_FORMS = (_PATH_SOURCE_SCHEMA, _SHIPPED_SOURCE_SCHEMA)
_SOURCE_SCHEMA = {"oneOf": list(_SOURCE_FORMS)}
_SCHEMA = {
    "type": "object",
    "required": ["guidelines"],
    "properties": {
        "guidelines": {
            "type": "object",
            "required": ["sources"],
            "additionalProperties": False,
            "properties": {
                "sources": {"type": "array", "items": _SOURCE_SCHEMA},
                "max_chars": {"type": "integer", "minimum": 1},
            },
        },
    },
}


class GuidelineConfigError(ValueError):
    """Repo-Parameter fehlt oder ist ungültig."""


def load_guideline_sources(root: Path) -> tuple[GuidelineSource, ...]:
    return guideline_sources_from(_read_document(root))


def load_guideline_max_chars(root: Path) -> int | None:
    """Grenze des Leitlinienblocks; ``None``: keine Grenze."""
    return guideline_max_chars_from(_read_document(root))


def declares_guidelines(root: Path) -> bool:
    """Ob die Repo-Parameter die Tabelle ``[guidelines]`` nennen; ihr
    Inhalt wird nicht geprüft."""
    return "guidelines" in _read_document(root)


def _read_document(root: Path) -> dict:
    path = root / CONFIG_FILE
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise _error(
            "guidelines", "nicht lesbar: " + type(exc).__name__
        ) from None
    except UnicodeDecodeError:
        raise _error("guidelines", "kein gültiges UTF-8") from None
    try:
        return tomllib.loads(raw)
    except tomllib.TOMLDecodeError:
        raise _error("guidelines", "kein gültiges TOML") from None


def guideline_sources_from(
    document: object,
) -> tuple[GuidelineSource, ...]:
    """Auch bereits geparste Repo-Parameter gegen den Vertrag prüfen."""
    return tuple(
        _source(item) for item in _checked_table(document)["sources"]
    )


def _source(item: dict) -> GuidelineSource:
    """Pfadquelle mit Seite oder ausgelieferte Quelle ``ki_dev:NAME``
    (Schlüssel ist der Verweis, eine Seite gibt es nicht)."""
    if "shipped" in item:
        return GuidelineSource(PurePosixPath(item["shipped"]), None)
    return GuidelineSource(
        PurePosixPath(item["yaml"]), PurePosixPath(item["document"])
    )


def guideline_max_chars_from(document: object) -> int | None:
    return _checked_table(document).get("max_chars")


def _checked_table(document: object) -> dict:
    """Tabelle ``[guidelines]``, gegen den Vertrag geprüft."""
    for error in Draft202012Validator(_SCHEMA).iter_errors(document):
        error = _source_form_error(error)
        path = ""
        for part in error.absolute_path:
            path += f"[{part}]" if isinstance(part, int) else f".{part}"
        path = path.lstrip(".")
        if error.validator == "required":
            missing = next(
                key for key in error.validator_value
                if key not in error.instance
            )
            path = f"{path}.{missing}".lstrip(".")
        raise _error(path or "(Wurzel)", "Vertrag verletzt")
    table = document["guidelines"]
    # jsonschema lässt 4000.0 als integer zu; gemeint ist der TOML-Typ.
    if isinstance(table.get("max_chars"), float):
        raise _error("guidelines.max_chars", "Vertrag verletzt")
    return table


def _source_form_error(error: ValidationError) -> ValidationError:
    """Bei einer Quelle den Fehler der gemeinten Form melden:
    ``shipped`` nennt die ausgelieferte, alles andere die Pfadform."""
    if error.validator != "oneOf":
        return error
    item = error.instance
    form = 1 if isinstance(item, dict) and "shipped" in item else 0
    return next(
        (e for e in error.context if e.schema_path[0] == form), error
    )


def _error(field: str, reason: str) -> GuidelineConfigError:
    return GuidelineConfigError(
        f"{CONFIG_FILE}: {field}: {reason}\n"
        f"Beispiel (keine Leitlinien im Repo):\n{EXAMPLE}"
    )
