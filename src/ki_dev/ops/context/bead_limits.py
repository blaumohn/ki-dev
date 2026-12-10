"""Lesender bd-Adapter für die Längengrenzen der Bead-Felder.

Gefragt wird bd, nicht die Datei in der Arbeitskopie: In einem
``git worktree`` gelten Speicher und ``config.yaml`` des Hauptordners.
Die Länge zählt allein ``bd lint``; zu lange Felder beim Anlegen lehnt
bd selbst ab, wenn ``validation.max-chars`` in ``config.yaml`` auf
``error`` steht. Meldungen nennen keine Rohausgabe.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from jsonschema import Draft202012Validator

from ki_dev.ops.context.beads_reader import (
    BeadsReadError,
    check_bead_id,
    run_bd,
)

LIMITED_FIELDS = (
    "description", "design", "acceptance_criteria", "notes",
)
LIMIT_PREFIX = "lint.max-chars."
REJECT_SWITCH = "validation.max-chars"
REJECT_VALUE = "error"
_CONFIG_SOURCE = "config.yaml"
_ENV_SOURCE = "env: "
_NO_STORE = "no_beads_directory"

_LIMIT = Draft202012Validator(
    {"type": "string", "pattern": r"\A[1-9][0-9]*\Z"}
)
_TEXT = {"type": "string", "minLength": 1}
_WHERE = Draft202012Validator(
    {"type": "object", "required": ["path"],
     "properties": {"path": _TEXT}}
)
_CONFIG = Draft202012Validator(
    {
        "type": "array",
        "items": {
            "type": "object",
            "required": ["key", "value", "source"],
            "properties": {
                "key": _TEXT,
                "value": {"type": "string"},
                "source": {"type": "string"},
            },
        },
    }
)
_COUNT = {"type": "integer", "minimum": 0}
_LINT = Draft202012Validator(
    {
        "type": "object",
        "required": ["results"],
        "properties": {
            "results": {
                "type": ["array", "null"],
                "items": {
                    "type": "object",
                    "properties": {
                        "too_long": {
                            "type": ["array", "null"],
                            "items": {
                                "type": "object",
                                "required": ["field", "chars", "max"],
                                "properties": {
                                    "field": _TEXT,
                                    "chars": _COUNT,
                                    "max": _COUNT,
                                    "hint": {"type": "string"},
                                },
                            },
                        }
                    },
                },
            }
        },
    }
)


@dataclass(frozen=True)
class BeadsConfig:
    """Speicherordner und die Grenzen aus dessen ``config.yaml``
    (Feld → Wert als Text, ungeprüft).

    ``known``: bd listet ``validation.max-chars``, gleich aus welcher
    Quelle, kann also zu lange Felder ablehnen. ``rejects``: der
    Schalter steht in ``config.yaml`` auf ``error``; Umgebung und
    Datenbank zählen nicht. ``switch_env``: Name der
    Umgebungsvariable, aus der bd den Schalter liest und die damit
    ``config.yaml`` überdeckt; sonst ``None``.
    """

    path: Path
    limits: Mapping[str, str]
    known: bool
    rejects: bool
    switch_env: str | None

    @property
    def file(self) -> Path:
        return self.path / _CONFIG_SOURCE


@dataclass(frozen=True)
class TooLong:
    field: str
    chars: int
    limit: int
    hint: str | None = None


def beads_config(workdir: Path) -> BeadsConfig | None:
    """Konfiguration aus Sicht des Arbeitsordners; ``None``, wenn bd
    keinen Speicher findet."""
    code, text, _ = run_bd(["--readonly", "where", "--json"], workdir)
    if code == 1 and _reports_no_store(text):
        return None
    where = _answer("where", code, text, _WHERE)
    code, text, _ = run_bd(
        ["--readonly", "config", "show", "--json"], workdir
    )
    entries = _answer("config show", code, text, _CONFIG)
    switch = [
        entry for entry in entries if entry["key"] == REJECT_SWITCH
    ]
    return BeadsConfig(
        Path(where["path"]),
        {
            entry["key"].removeprefix(LIMIT_PREFIX): entry["value"]
            for entry in entries
            if entry["key"].startswith(LIMIT_PREFIX)
            and entry["source"] == _CONFIG_SOURCE
        },
        known=bool(switch),
        rejects=any(
            entry["source"] == _CONFIG_SOURCE
            and entry["value"] == REJECT_VALUE
            for entry in switch
        ),
        switch_env=next(
            (
                entry["source"].removeprefix(_ENV_SOURCE)
                for entry in switch
                if entry["source"].startswith(_ENV_SOURCE)
            ),
            None,
        ),
    )


def missing_limits(
    limits: Mapping[str, str],
) -> tuple[tuple[str, str], ...]:
    """Je unbrauchbarer Grenze Feld und Befund, ohne den Wert."""
    problems = []
    for field in LIMITED_FIELDS:
        if field not in limits:
            problems.append((field, "fehlt"))
        elif not _LIMIT.is_valid(limits[field]):
            problems.append((field, "keine positive ganze Zahl"))
    return tuple(problems)


def too_long(bead_id: str, workdir: Path) -> tuple[TooLong, ...]:
    """Zu lange Felder laut ``bd lint``; andere Befunde zählen nicht."""
    check_bead_id(bead_id)
    code, text, _ = run_bd(
        ["--readonly", "lint", bead_id, "--json"], workdir
    )
    report = _answer("lint", code, text, _LINT)
    return tuple(
        TooLong(
            item["field"], item["chars"], item["max"], item.get("hint")
        )
        for result in report["results"] or ()
        for item in result.get("too_long") or ()
    )


def _reports_no_store(text: str) -> bool:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return False
    return isinstance(data, dict) and data.get("error") == _NO_STORE


def _answer(
    command: str, code: int, text: str, schema: Draft202012Validator,
):
    if code != 0:
        raise BeadsReadError(
            f"bd {command} endete mit Exit-Code {code}"
        )
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        raise _unusable(command) from None
    if not schema.is_valid(data):
        raise _unusable(command)
    return data


def _unusable(command: str) -> BeadsReadError:
    return BeadsReadError(
        f"bd {command} lieferte keine brauchbare Antwort"
    )
