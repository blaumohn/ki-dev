"""Lesender Beads-Adapter: bd --readonly show BEAD_ID --json."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from jsonschema import Draft202012Validator
from plumbum import CommandNotFound, local
from plumbum.commands.processes import ProcessTimedOut, run_proc

from ki_dev.ops.context.bead_input import BeadInput, GuidelineLevel
from ki_dev.ops.context.contract import (
    NONEMPTY_TEXT_SCHEMA,
    PARENT_CONTEXT_MAX_CHARS,
    PARENT_CONTEXT_SCHEMA,
)
from ki_dev.ops.context.guidelines import ID_SCHEMA
from ki_dev.ops.context.source_bead import (
    SOURCE_SCHEMA,
    SourceBead,
    source_bead,
)

BD_PROGRAM = "bd"
BD_TIMEOUT_S = 10
# Feste Fehlerangabe von ``bd show --json`` (bd 1.3) auf stdout, wenn
# kein Bead zur ID existiert.
_BD_NOT_FOUND = "no issues found matching the provided IDs"
_BD_NO_DATABASE = b"Error: no beads database found"

# Auswahl der Leitlinien-Einträge: Quelle (YAML-Pfad) -> add/remove.
_ID_LIST_SCHEMA = {
    "type": "array",
    "minItems": 1,
    "uniqueItems": True,
    "items": ID_SCHEMA,
}
_GUIDELINES_SCHEMA = {
    "type": "object",
    "minProperties": 1,
    "additionalProperties": {
        "type": "object",
        "minProperties": 1,
        "additionalProperties": False,
        "properties": {
            "add": _ID_LIST_SCHEMA,
            "remove": _ID_LIST_SCHEMA,
        },
    },
}

# Metadaten-Vertrag (Technikleitlinie) für jeden gelesenen Vorgang,
# eigenen wie Eltern: ``metadata`` und ``handoff`` dürfen fehlen,
# vorhanden müssen es Objekte sein. ``source_refs`` prüft
# validate_bead_input, ebenso das Vokabular von ``model_tier``;
# unbekannte Felder bleiben erlaubt.
_METADATA_SCHEMA = {
    "type": "object",
    "properties": {
        "metadata": {
            "type": "object",
            "properties": {
                "handoff": {
                    "type": "object",
                    "properties": {
                        "parent_context": PARENT_CONTEXT_SCHEMA,
                        "guidelines": _GUIDELINES_SCHEMA,
                        "model_tier": NONEMPTY_TEXT_SCHEMA,
                    },
                }
            },
        }
    },
}


_GUIDELINES_PATH = ("metadata", "handoff", "guidelines")


class BeadsReadError(RuntimeError):
    """bd lieferte keinen brauchbaren Bead (Adapterfehler)."""


class BeadNotFoundError(BeadsReadError):
    """bd kennt keinen Bead zur ID."""


class InvalidBeadIdError(BeadsReadError):
    """Bead-ID ist leer oder sieht wie eine Option aus."""


def read_issue(bead_id: str, workdir: Path) -> BeadInput:
    """Einen Bead lesen und zu normalisierten Rohwerten machen."""
    return _issue_of(_read_raw(bead_id, workdir), workdir)


def bead_exists(bead_id: str, workdir: Path) -> bool:
    """Ob bd einen Bead mit genau dieser vollen ID liefert; bd löst
    auch Abkürzungen auf. Jeder andere Fehler als „nicht gefunden“
    bleibt :class:`BeadsReadError`."""
    try:
        stdout = _show(bead_id, workdir)
    except BeadNotFoundError:
        return False
    found = _only_object(stdout).get("id")
    if not isinstance(found, str):
        raise BeadsReadError("bd lieferte einen Bead ohne id")
    return found == bead_id


def read_source(bead_id: str, workdir: Path) -> SourceBead | None:
    """Quellenangaben eines Beads; ``None``, wenn bd ihn nicht kennt.
    Liefert bd zu einer Kurzform einen anderen Bead, gilt er wie bei
    :func:`bead_exists` als nicht vorhanden. Jeder andere Fehler bleibt
    :class:`BeadsReadError`."""
    try:
        raw = _only_object(_show(bead_id, workdir))
    except BeadNotFoundError:
        return None
    if raw.get("id") != bead_id:
        return None
    _check_metadata(raw, _METADATA_SCHEMA)
    _check_metadata(raw, SOURCE_SCHEMA)
    return source_bead(raw)


def _issue_of(raw: dict, workdir: Path) -> BeadInput:
    _check_metadata(raw, _METADATA_SCHEMA)
    sections, parents, levels = _parent_chain(raw, workdir)
    own = _guideline_level(raw)
    return replace(
        _normalize(raw),
        parent_context=sections,
        parent_ids=parents,
        guideline_levels=(*levels, *own),
    )


def _read_raw(bead_id: str, workdir: Path) -> dict:
    return _single_object(_show(bead_id, workdir), bead_id)


def _show(bead_id: str, workdir: Path) -> str:
    check_bead_id(bead_id)
    return _run_bd(
        ["--readonly", "show", bead_id, "--json"], workdir, bead_id
    )


def _parent_chain(
    raw: dict, workdir: Path
) -> tuple[
    tuple[tuple[str, str], ...],
    tuple[str, ...],
    tuple[GuidelineLevel, ...],
]:
    """Eltern-Abschnitte (Wurzel → nah), Eltern-IDs (nah → fern) und
    Leitlinienebenen der Eltern (Wurzel → nah). Jeder Eltern-Vorgang
    der Kette braucht einen Abschnitt; fehlende meldet
    :func:`_present_sections` gesammelt nach dem Durchlauf."""
    parents = []
    found: list[tuple[str, str | None]] = []
    levels: list[GuidelineLevel] = []
    seen = {raw["id"]}
    while parent := _parent(raw):
        if parent in seen:
            raise BeadsReadError("Zyklus in der Elternkette")
        seen.add(parent)
        parents.append(parent)
        raw = _read_raw(parent, workdir)
        _check_metadata(raw, _METADATA_SCHEMA)
        found.append((parent, _own_parent_context(raw)))
        levels.extend(_guideline_level(raw))
    sections = _present_sections(found)
    return (
        tuple(reversed(sections)),
        tuple(parents),
        tuple(reversed(levels)),
    )


def _present_sections(
    found: list[tuple[str, str | None]],
) -> list[tuple[str, str]]:
    """Eltern-Abschnitte, wenn keiner fehlt; sonst alle Eltern ohne
    Abschnitt (nah → Wurzel) in einer Meldung ablehnen. Sie nennt nur
    IDs, Feldpfad und Grenze, keine Werte."""
    missing = [parent for parent, text in found if text is None]
    if missing:
        raise BeadsReadError(
            "Eltern-Abschnitt fehlt (metadata.handoff.parent_context): "
            + ", ".join(missing)
            + ". Abhilfe: dort Ziel und Idee eintragen, höchstens "
            + f"{PARENT_CONTEXT_MAX_CHARS} Zeichen."
        )
    return [
        (parent, text) for parent, text in found if text is not None
    ]


def _guideline_level(raw: dict) -> tuple[GuidelineLevel, ...]:
    # Form von metadata/handoff ist durch _check_metadata gesichert.
    handoff = raw.get("metadata", {}).get("handoff", {})
    chosen = handoff.get("guidelines")
    if chosen is None:
        return ()
    return (
        GuidelineLevel(
            raw["id"],
            {
                source: (
                    tuple(entry.get("add", ())),
                    tuple(entry.get("remove", ())),
                )
                for source, entry in chosen.items()
            },
        ),
    )


def _own_parent_context(raw: dict) -> str | None:
    """Abschnitt, den dieser Vorgang seinen Kindern mitgibt."""
    handoff = raw.get("metadata", {}).get("handoff", {})
    return handoff.get("parent_context")


def _check_metadata(raw: dict, schema: dict) -> None:
    """Ungültige Metadaten sichtbar ablehnen, nur mit Feldpfaden."""
    paths = {
        _dotted(tuple(error.absolute_path))
        for error in Draft202012Validator(schema).iter_errors(raw)
    }
    if paths:
        raise BeadsReadError(
            f"Ungültige Metadaten in Bead {raw['id']}: "
            + ", ".join(sorted(paths))
        )


def _dotted(path: tuple) -> str:
    """Feldpfad mit Listenindex und Quelle in eckigen Klammern, etwa
    ``metadata.handoff.guidelines[QUELLE].add[0]``."""
    text = ""
    for position, part in enumerate(path):
        if isinstance(part, int) or path[:position] == _GUIDELINES_PATH:
            text += f"[{part}]"
        else:
            text += f".{part}" if text else str(part)
    return text


def _parent(raw: dict) -> str | None:
    dependencies = raw.get("dependencies", [])
    if not isinstance(dependencies, list) or any(
        not isinstance(item, dict) for item in dependencies
    ):
        raise BeadsReadError(
            "Ungültige Elternbeziehungen in bd-Antwort"
        )
    parents = [
        item.get("id")
        for item in dependencies
        if item.get("dependency_type") == "parent-child"
    ]
    if len(parents) > 1 or any(
        not isinstance(parent, str) or not parent.strip()
        for parent in parents
    ):
        raise BeadsReadError(
            "Ungültige oder mehrdeutige Elternbeziehung"
        )
    return next(iter(parents), None)


def check_bead_id(bead_id: str) -> None:
    if not bead_id.strip() or bead_id.startswith("-"):
        raise InvalidBeadIdError(
            "BEAD_ID darf nicht leer sein und nicht mit '-' beginnen"
        )


def _run_bd(args: list[str], workdir: Path, bead_id: str) -> str:
    code, text, stderr = run_bd(args, workdir)
    if code != 0:
        missing = _is_not_found(text)
        error = BeadNotFoundError if missing else BeadsReadError
        raise error(_failure_message(code, text, stderr, bead_id))
    return text


def run_bd(args: list[str], workdir: Path) -> tuple[int, str, bytes]:
    """bd ausführen: Exitcode, stdout als UTF-8 und rohes stderr.

    Start-, Zeit- und Dekodierfehler sind ``BeadsReadError``; den
    Exitcode deutet der Aufrufer.
    """
    try:
        command = local[BD_PROGRAM][tuple(args)]
    except CommandNotFound:
        raise BeadsReadError("bd wurde nicht gefunden") from None
    try:
        code, stdout, stderr = _run_bytes(command, workdir)
        text = stdout.decode("utf-8")
    except ProcessTimedOut:
        raise BeadsReadError(
            f"bd antwortete nicht innerhalb von {BD_TIMEOUT_S} s"
        ) from None
    except FileNotFoundError:
        raise BeadsReadError("bd wurde nicht gefunden") from None
    except (OSError, UnicodeDecodeError) as exc:
        raise BeadsReadError(
            f"bd konnte nicht gelesen werden ({type(exc).__name__})"
        ) from None
    return code, text, stderr


def _run_bytes(command, workdir: Path) -> tuple[int, bytes, bytes]:
    """Plumbum ohne eigene Dekodierung: ``run`` würde nach der
    Locale-Kodierung mit errors="ignore" dekodieren und Zeichen still
    verlieren. Der Aufrufer dekodiert die Rohbytes strikt als UTF-8."""
    proc = command.popen(cwd=workdir)
    proc.custom_encoding = None
    return run_proc(proc, None, BD_TIMEOUT_S)


def _failure_message(
    code: int, stdout: str, stderr: bytes, bead_id: str
) -> str:
    if (
        code == 1
        and not stdout
        and _BD_NO_DATABASE in stderr.splitlines()
    ):
        return (
            "bd findet für den Arbeitsordner keine Beads-Datenbank. "
            "BEADS_DIR auf das .beads-Verzeichnis des Projekts setzen."
        )
    if _is_not_found(stdout):
        return f"Bead {bead_id} nicht gefunden"
    return f"bd endete mit Exit-Code {code}"


def _is_not_found(stdout: str) -> bool:
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError:
        return False
    return isinstance(data, dict) and data.get("error") == _BD_NOT_FOUND


def _single_object(stdout: str, bead_id: str) -> dict:
    found = _only_object(stdout)
    if found.get("id") != bead_id:
        raise BeadsReadError(
            "bd lieferte einen Bead mit abweichender id"
        )
    return found


def _only_object(stdout: str) -> dict:
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise BeadsReadError("bd lieferte kein gültiges JSON") from exc
    if not (
        isinstance(data, list)
        and len(data) == 1
        and isinstance(data[0], dict)
    ):
        raise BeadsReadError(
            "bd-Antwort ist keine Liste mit genau einem Objekt"
        )
    return data[0]


def _normalize(raw: dict) -> BeadInput:
    return BeadInput(
        id=raw.get("id"),
        title=raw.get("title"),
        description=raw.get("description"),
        design=raw.get("design"),
        acceptance_criteria=raw.get("acceptance_criteria"),
        source_refs=_handoff_value(raw, "source_refs"),
        model_tier=_handoff_value(raw, "model_tier"),
    )


def _handoff_value(raw: dict, key: str) -> object:
    # Form von metadata/handoff ist durch _check_metadata gesichert.
    return raw.get("metadata", {}).get("handoff", {}).get(key)
