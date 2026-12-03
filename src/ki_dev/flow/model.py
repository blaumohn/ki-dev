"""Abläufe laden, Kataloge zusammenführen und Daten binden."""

from __future__ import annotations

import re
import tomllib
from dataclasses import replace
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import cast

from jsonschema import Draft202012Validator

from ki_dev.flow.binding import parse_bindings
from ki_dev.flow.catalog import (
    merge_shared,
    merge_vocabulary,
    require_patterns,
)
from ki_dev.flow.contract import (
    FINAL_KIND,
    HISTORY,
    PASS,
    WAIT_KIND,
    FindingClass,
    Flow,
    FlowError,
    Operation,
    State,
    Transition,
    Turn,
    Verdict,
    Vocabulary,
)
from ki_dev.flow.feedback import load_phase_feedback
from ki_dev.flow.origins import inputs_of
from ki_dev.flow.pattern import expand
from ki_dev.flow.pattern_inputs import PatternError
from ki_dev.flow.pattern_schema import (
    _CHART_VALIDATOR,
    _PATTERN_VALIDATOR,
)
from ki_dev.flow.roles import resolve_role
from ki_dev.flow.schema import _check_schema
from ki_dev.flow.statechart import (
    StatechartError,
    chart_of,
    edges_of,
    table_of,
)
from ki_dev.flow.templates import SHIPPED
from ki_dev.flow.validation import (
    _check_relations,
    reaching_final,
    targets,
)
from ki_dev.fsm import FsmError, load_statechart

__all__ = [
    "FINAL_KIND", "HISTORY", "PASS", "WAIT_KIND", "FindingClass",
    "Flow", "FlowError", "Operation", "State", "Transition", "Turn",
    "Verdict", "Vocabulary", "load_flow", "load_flow_file",
    "parse_flow", "reaching_final", "read_raw", "targets",
    "with_pattern_catalog",
]


def load_flow(name: str) -> Flow:
    """Mitgelieferten Ablauf ``ki_dev/flow/<name>.toml`` laden.

    I/O-Grenze: Aufrufer laden einmal und reichen das geprüfte Objekt
    ausdrücklich weiter."""
    resource = SHIPPED.joinpath(f"{name}.toml")
    try:
        text = resource.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise FlowError(f"unbekannter Ablauf: {name}") from exc
    return _parse_text(text, f"{name}.toml", SHIPPED)


def load_flow_file(path: Path) -> Flow:
    """Ablauf aus einer gefundenen Datei laden (``ki-dev -f``)."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise FlowError(
            f"{path}: nicht lesbar "
            f"({exc.strerror or type(exc).__name__})"
        ) from exc
    return _parse_text(text, str(path), path.resolve().parent)


def _parse_text(text: str, where: str, root: Traversable) -> Flow:
    try:
        raw = tomllib.loads(text)
    except (tomllib.TOMLDecodeError, UnicodeError) as exc:
        raise FlowError(f"{where}: kein gültiges TOML") from exc
    try:
        return parse_flow(raw, root)
    except FlowError as exc:
        raise FlowError(f"{where}: {exc}") from exc


def read_raw(name: str) -> dict:
    """Rohdaten eines mitgelieferten Ablaufs (Werkzeuge, Tests)."""
    resource = SHIPPED.joinpath(f"{name}.toml")
    return tomllib.loads(resource.read_text(encoding="utf-8"))


def parse_flow(raw: object, root: Traversable = SHIPPED) -> Flow:
    """Ablauf mit ``[statechart]`` oder mit Mustern lesen: erst die
    flache Tabelle bilden, dann Schema, dann Beziehungen prüfen.
    ``root`` ist das Verzeichnis der Ablaufdatei."""
    if isinstance(raw, dict) and "statechart" in raw:
        return _parse_statechart(raw, root)
    raw, pattern_ops = _merge_catalogs(raw, root)
    _check_schema(raw, _PATTERN_VALIDATOR)
    feedback = load_phase_feedback(cast(dict, raw), Path.cwd())
    where = f"{cast(dict, raw).get('name')}.toml"
    try:
        table = expand(cast(dict, raw), where)
    except PatternError as exc:
        raise FlowError(str(exc)) from exc
    return replace(
        _flow(table, where, root),
        phases=tuple(phase["id"] for phase in raw.get("phase", ())),
        phase_feedback=feedback,
        pattern_ops=pattern_ops,
    )


# Quelle eines Musterkatalogs: ``ki_dev:NAME`` aus dem Gerüst
# (``ki_dev/flow/patterns/NAME.toml``) oder ``./PFAD`` relativ zur
# Ablaufdatei (``PFAD.toml``); einen Rückfall gibt es nicht.
_LOCAL = r"\./(?!.*\.\.)[A-Za-z0-9_][A-Za-z0-9_./-]*"
_CATALOG = rf"^(ki_dev:[a-z_]+|{_LOCAL})$"
_SHIPPED_PREFIX = "ki_dev:"


def with_pattern_catalog(
    raw: object, root: Traversable = SHIPPED
) -> object:
    """Gemeinsame Muster und Teile aus den Katalogen in
    ``pattern_catalog`` einsetzen. Ein Katalog darf neben ``[pattern]``
    gemeinsame Abschnitte tragen (Vokabular, Befundklassen, Zustände):
    Listen (``state``, ``transition``) werden angehängt, alles andere
    darf der Ablauf nicht überschreiben. Ausnahme: ``ops`` kann das
    Katalogmodul durch ein Paketmodul mit zusätzlichen CLI-Befehlen
    ergänzen. ``vocabulary`` ergänzt der Ablauf um eigene Namen
    (:func:`~ki_dev.flow.catalog.merge_vocabulary`)."""
    return _merge_catalogs(raw, root)[0]


def _merge_catalogs(
    raw: object, root: Traversable
) -> tuple[object, str | None]:
    """Wie :func:`with_pattern_catalog`, dazu das Ops-Modul der
    Kataloge, wenn der Ablauf ein eigenes ``ops`` nennt (Grundlage des
    Standard-Paketvertrags,
    :func:`ki_dev.handoff.package.load_package_ops`)."""
    if not isinstance(raw, dict) or "pattern_catalog" not in raw:
        return raw, None
    raw = dict(raw)
    own_ops = "ops" in raw
    _check_schema(
        raw["pattern_catalog"],
        Draft202012Validator(
            {
                "type": "array",
                "uniqueItems": True,
                "items": {"type": "string"},
            }
        ),
    )
    patterns = {}
    shared = {}
    for name in raw["pattern_catalog"]:
        if not re.fullmatch(_CATALOG, name):
            raise FlowError(
                f"pattern_catalog: {name} ohne Quelle; ki_dev:NAME "
                "(Gerüst) oder ./PFAD (relativ zur Ablaufdatei)"
            )
        resource = _catalog(name, root)
        try:
            library = tomllib.loads(
                resource.read_text(encoding="utf-8")
            )
        except FileNotFoundError as exc:
            raise FlowError(
                f"pattern_catalog: {name} fehlt ({resource})"
            ) from exc
        require_patterns(library, resource)
        _check_schema(library, _PATTERN_VALIDATOR)
        for key, value in library.pop("pattern").items():
            if key in patterns:
                raise FlowError(f"pattern_catalog: {key} doppelt")
            patterns[key] = value
        for key, value in library.items():
            if key in _SHARED_LISTS:
                raw[key] = [*raw.get(key, ()), *value]
            elif key in shared:
                value = merge_shared(shared[key], value, key)
                shared[key] = raw[key] = value
            elif key == "ops" and key in raw:
                shared[key] = value
                continue
            elif key == "vocabulary" and key in raw:
                shared[key] = raw[key] = merge_vocabulary(
                    value, raw[key], name
                )
            elif key in raw:
                raise FlowError(
                    f"{key}: überschreibt gemeinsamen Teil aus "
                    f"pattern_catalog {name}"
                )
            else:
                shared[key] = raw[key] = value
    local = raw.get("pattern", {})
    if local:
        _check_schema({"pattern": local}, _PATTERN_VALIDATOR)
    if set(patterns) & set(local):
        raise FlowError("pattern: überschreibt gemeinsames Muster")
    return {
        **{k: v for k, v in raw.items() if k != "pattern_catalog"},
        "pattern": {**patterns, **local},
    }, cast(str | None, shared.get("ops") if own_ops else None)


_SHARED_LISTS = ("state", "transition")


def _catalog(name: str, root: Traversable) -> Traversable:
    if name.startswith(_SHIPPED_PREFIX):
        return SHIPPED.joinpath(
            "patterns", f"{name.removeprefix(_SHIPPED_PREFIX)}.toml"
        )
    return root.joinpath(f"{name.removeprefix('./')}.toml")


def _parse_statechart(raw: dict, root: Traversable) -> Flow:
    """FSM-Kern laden (Schema der Bibliothek), Fachschicht prüfen und
    die flache Sicht daraus ableiten."""
    _check_schema(raw, _CHART_VALIDATOR)
    where = f"{raw['name']}.toml"
    try:
        table = table_of(raw, HISTORY)
    except StatechartError as exc:
        raise FlowError(f"{where}: statechart: {exc}") from exc
    return _flow(
        table, where, root,
        (raw["statechart"], edges_of(raw["statechart"], HISTORY)),
    )


def _flow(
    table: dict,
    where: str,
    root: Traversable,
    chart: tuple[dict, dict] | None = None,
) -> Flow:
    """Flow aus der flachen Tabelle; ohne geschriebenes
    ``[statechart]`` wird es aus der Tabelle erzeugt. Die Bibliothek
    prüft es in beiden Fällen beim Laden."""
    _check_schema(table)
    flow = Flow(
        name=table["name"],
        start=table["start"],
        final=tuple(table["final"]),
        vocabulary=_vocabulary(
            table["vocabulary"], table.get("required", {})
        ),
        states=_states(table["state"], table.get("roles", {}), where),
        roles=table.get("roles", {}),
        transitions=tuple(
            transition
            for item in table["transition"]
            for transition in _transitions(item)
        ),
        finding_classes={
            name: FindingClass(**item)
            for name, item in table.get("finding_class", {}).items()
        },
        priority=tuple(table.get("priority", ())),
        pass_effect=table.get("pass_effect"),
        write_events=table.get("write_event", {}),
        review_questions={
            name: item["text"]
            for name, item in table.get("review_question", {}).items()
        },
        criteria_markers=tuple(table.get("criteria_markers", ())),
        templates=table.get("templates", table["name"]),
        ops=table.get("ops"),
        root=root,
        bindings=parse_bindings(table.get("op", {})),
    )
    _check_relations(flow, where)
    try:
        statechart, edges = chart or chart_of(table, HISTORY)
        load_statechart(statechart)
    except (FsmError, StatechartError) as exc:
        raise FlowError(f"{where}: statechart: {exc}") from exc
    return replace(
        flow,
        statechart=statechart,
        edges={
            key: _transition(item, key[2])
            for key, item in edges.items()
        },
    )


def _vocabulary(item: dict, required: dict) -> Vocabulary:
    return Vocabulary(
        kinds=tuple(item["kinds"]),
        events=tuple(item["events"]),
        guards=tuple(item.get("guards", ())),
        actions=tuple(item.get("actions", ())),
        escalations=tuple(item.get("escalations", ())),
        operations=tuple(item.get("operations", ())),
        context=tuple(item.get("context", ())),
        required={
            kind: tuple(events) for kind, events in required.items()
        },
    )


def _states(
    items: list[dict], roles: dict, where: str
) -> dict[str, State]:
    states: dict[str, State] = {}
    for index, item in enumerate(items):
        if item["id"] in states:
            raise FlowError(
                f"{where}: state.{index}.id: doppelt ({item['id']})"
            )
        states[item["id"]] = State(
            id=item["id"],
            kind=item["kind"],
            purpose=item.get("purpose"),
            actor=item.get("actor"),
            answer_schema=item.get("answer_schema"),
            operations=tuple(
                _operation(op, roles, f"{where}: Phase {item['id']}")
                for op in item.get("operation", ())
            ),
        )
    return states


def _operation(item: dict, roles: dict, where: str) -> Operation:
    return Operation(
        item["do"],
        tuple(item.get("cond", ())),
        item.get("template"),
        tuple(use["use"] for use in item.get("context", ())),
        item.get("repeatable", False), item.get("failure"),
        tuple(item.get("require", ())),
        resolve_role(item.get("role"), roles, where),
        inputs_of(item),
        item.get("turn_key"), item.get("session"),
        None if "questions" not in item else tuple(item["questions"]),
        item.get("assignment"),
    )


def _transitions(item: dict) -> tuple[Transition, ...]:
    """``source`` als Liste ist dieselbe Kante aus mehreren Zuständen
    (flache Form eines gemeinsamen Elternzustands in SCXML)."""
    sources = (
        item["source"]
        if isinstance(item["source"], list)
        else [item["source"]]
    )
    return tuple(_transition(item, source) for source in sources)


def _transition(item: dict, source: str) -> Transition:
    return Transition(
        source=source,
        event=item["event"],
        target=item["target"],
        cond=tuple(item.get("cond", ())),
        actions=tuple(item.get("actions", ())),
        escalation=item.get("escalation"),
        hint=item.get("hint"),
        turn=_edge_turn(item),
        inputs=inputs_of(item),
    )


def _edge_turn(item: dict) -> Turn | None:
    if "template" not in item:
        return None
    return Turn(
        item["template"],
        tuple(use["use"] for use in item.get("context", ())),
        item.get("turn_key"),
    )


