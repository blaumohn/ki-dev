"""Beziehungsprüfungen und Erreichbarkeit geprüfter Abläufe."""

from collections.abc import Iterable

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from ki_dev.flow.contract import (
    FINAL_KIND,
    HISTORY,
    WAIT_KIND,
    Flow,
    FlowError,
    Operation,
    State,
    Transition,
)
from ki_dev.flow.origins import Origin, origin_names
from ki_dev.flow.templates import text


def _check_relations(flow: Flow, where: str) -> None:
    _check_kinds(flow, where)
    _check_classes(flow, where)
    _check_write_events(flow, where)
    _check_endpoints(flow, where)
    _check_operations(flow, where)
    _check_bindings(flow, where)
    _check_transitions(flow, where)
    _check_guard_order(flow, where)
    _check_required_events(flow, where)
    _check_end_reachable(flow, where)


def _check_kinds(flow: Flow, where: str) -> None:
    known = set(flow.vocabulary.kinds)
    if FINAL_KIND not in known:
        raise FlowError(
            f"{where}: vocabulary.kinds: {FINAL_KIND} fehlt"
        )
    for state in flow.states.values():
        if state.kind not in known:
            raise FlowError(
                f"{where}: state {state.id}: unbekannte kind "
                f"{state.kind}"
            )
    for kind in flow.vocabulary.required:
        if kind not in known:
            raise FlowError(
                f"{where}: required.{kind}: unbekannte kind"
            )


def _check_classes(flow: Flow, where: str) -> None:
    if set(flow.priority) != set(flow.finding_classes):
        raise FlowError(
            f"{where}: priority: muss genau die Befundklassen nennen"
        )


def _check_write_events(flow: Flow, where: str) -> None:
    for event in flow.write_events:
        if event not in flow.vocabulary.events:
            raise FlowError(
                f"{where}: write_event.{event}: unbekanntes Ereignis"
            )


def _check_endpoints(flow: Flow, where: str) -> None:
    for key, state in (
        ("start", flow.start),
        *(("final", end) for end in flow.final),
    ):
        if state not in flow.states:
            raise FlowError(
                f"{where}: {key}: unbekannter Zustand {state}"
            )
    for state in flow.states.values():
        is_end = state.id in flow.final
        if is_end != (state.kind == FINAL_KIND):
            raise FlowError(
                f"{where}: state {state.id}: kind {FINAL_KIND} genau "
                "für die Zustände in ende"
            )


def _names(guards: Iterable[str]) -> set[str]:
    return {guard.removeprefix("!") for guard in guards}


def _require_template(flow: Flow, name: str, label: str) -> None:
    """Die Rollenvorlage muss als Datei neben der Ablaufdatei vorliegen
    (Ladefehler früh)."""
    try:
        text(flow.templates, name, flow.root)
    except FileNotFoundError as exc:
        raise FlowError(
            f"{label}.template: Vorlage "
            f"{flow.root}/templates/{flow.templates}/{name}.txt fehlt"
        ) from exc


def _check_operations(flow: Flow, where: str) -> None:
    vocabulary = flow.vocabulary
    for state in flow.states.values():
        _check_answer_schema(flow, state, where)
        _check_halt_questions(state, where)
        for index, op in enumerate(state.operations):
            label = f"{where}: state {state.id}: operation.{index}"
            if op.do not in vocabulary.operations:
                raise FlowError(
                    f"{label}: unbekannte Operation {op.do}"
                )
            if op.session not in (None, "fresh"):
                raise FlowError(
                    f"{label}.session: nur \"fresh\" erlaubt"
                )
            _require_known(
                _names(op.cond),
                vocabulary.guards,
                f"{label}.cond",
                "Wächter",
            )
            _require_known(
                set(op.context),
                vocabulary.context,
                f"{label}.context",
                "Kontextbausteine",
            )
            if op.template is not None:
                _require_template(flow, op.template, label)
            _check_questions(flow, op, label)
            _check_assignment(flow, op, f"{label}.assignment")
            for name, origin in op.inputs:
                _require_origin(flow, origin, f"{label}.input.{name}")
            if op.failure is not None and not any(
                t.source == state.id and t.event == op.failure
                for t in flow.transitions
            ):
                raise FlowError(
                    f"{label}.failure: {op.failure} hat in "
                    f"{state.id} keine Kante"
                )
            last = index == len(state.operations) - 1
            if not op.cond and not last:
                raise FlowError(
                    f"{label}: ohne cond nur als letzte Operation"
                )


def _check_questions(flow: Flow, op: Operation, label: str) -> None:
    """Jede gewählte Prüffrage steht im Katalog ``review_question``."""
    for index, name in enumerate(op.questions or ()):
        if name not in flow.review_questions:
            raise FlowError(
                f"{label}.questions.{index}: Prüffrage {name} unbekannt"
            )


def _check_assignment(
    flow: Flow, op: Operation, label: str
) -> None:
    """Der Auftrag steht an einem Zustand mit Übergabe derselben
    Rolle, der selbst nicht weiterverweist."""
    if op.assignment is None:
        return
    _require_state(flow, op.assignment, label)
    turns = [
        other for other in flow.state(op.assignment).operations
        if other.turn is not None and other.do not in flow.bindings
    ]
    if not turns or turns[0].role != op.role:
        raise FlowError(
            f"{label}: {op.assignment} hat keine Übergabe "
            "derselben Rolle"
        )
    if turns[0].assignment is not None:
        raise FlowError(
            f"{label}: {op.assignment} verweist selbst "
            "auf einen Auftrag"
        )


def _check_answer_schema(flow: Flow, state: State, where: str) -> None:
    schema = state.answer_schema
    if schema is None:
        return
    label = f"{where}: state.{state.id}.answer_schema"
    if not any(
        op.turn is not None and op.do not in flow.bindings
        for op in state.operations
    ):
        raise FlowError(f"{label}: nur für Turn-Zustände zulässig")
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as exc:
        path = ".".join(map(str, exc.absolute_path)) or "$"
        raise FlowError(
            f"{label}.{path}: ungültiges JSON Schema"
        ) from exc


def _check_halt_questions(state: State, where: str) -> None:
    """Fragen stehen nur an einem Halt beim Menschen: an einem Zustand
    mit Übergabe, die keine Rolle bearbeitet."""
    if state.halt_questions is None:
        return
    turns = [op for op in state.operations if op.turn is not None]
    if not turns or any(op.role is not None for op in turns):
        raise FlowError(
            f"{where}: state.{state.id}.halt_questions: nur für "
            "Turn-Zustände ohne role zulässig"
        )


def _check_transitions(flow: Flow, where: str) -> None:
    vocabulary = flow.vocabulary
    events = set(vocabulary.events)
    for index, t in enumerate(flow.transitions):
        label = f"{where}: transition.{index}"
        _require_state(flow, t.source, f"{label}.source")
        if t.target == HISTORY:
            if flow.state(t.source).kind != WAIT_KIND:
                raise FlowError(
                    f"{label}.target: {HISTORY} nur aus kind "
                    f"{WAIT_KIND}"
                )
        else:
            _require_state(flow, t.target, f"{label}.target")
        if t.event not in events:
            raise FlowError(
                f"{label}.bei: unbekanntes Ereignis {t.event}"
            )
        _require_known(
            _names(t.cond),
            vocabulary.guards,
            f"{label}.cond",
            "Wächter",
        )
        _require_known(
            set(t.actions),
            vocabulary.actions,
            f"{label}.actions",
            "Aktion",
        )
        if t.escalation is not None:
            _require_known(
                {t.escalation},
                vocabulary.escalations,
                f"{label}.escalation",
                "Eskalation",
            )
        for name, origin in t.inputs:
            _require_origin(flow, origin, f"{label}.input.{name}")
        if t.turn is not None:
            _require_known(
                set(t.turn.context),
                vocabulary.context,
                f"{label}.context",
                "Kontextbausteine",
            )
            _require_template(flow, t.turn.template, label)


def _require_state(flow: Flow, state: str, label: str) -> None:
    if state not in flow.states:
        raise FlowError(f"{label}: unbekannter Zustand {state}")


def _require_origin(flow: Flow, origin: Origin, label: str) -> None:
    for state in origin_names(origin):
        _require_state(flow, state, label)


def _require_known(
    names: set[str], known: Iterable[str], label: str, kind: str
) -> None:
    unknown = sorted(names - set(known))
    if unknown:
        raise FlowError(
            f"{label}: unbekannte {kind} {', '.join(unknown)}"
        )


def _check_guard_order(flow: Flow, where: str) -> None:
    """Gleiche (von, bei) nur mit Wächtern; ungeschützt zuletzt."""
    groups: dict[tuple[str, str], list[Transition]] = {}
    for t in flow.transitions:
        groups.setdefault((t.source, t.event), []).append(t)
    for (source, event), group in groups.items():
        for t in group[:-1]:
            if not t.cond:
                raise FlowError(
                    f"{where}: doppelter Übergang {source} bei {event}"
                )


def _check_required_events(flow: Flow, where: str) -> None:
    required = flow.vocabulary.required
    for state in flow.states.values():
        present = {t.event for t in flow.outgoing(state.id)}
        missing = set(required.get(state.kind, ())) - present
        if missing:
            raise FlowError(
                f"{where}: state {state.id}: fehlende Ereignisse "
                f"{', '.join(sorted(missing))}"
            )
        if state.kind == FINAL_KIND and present:
            raise FlowError(
                f"{where}: state {state.id}: Ende ohne Übergänge"
            )


def targets(flow: Flow, transition: Transition) -> set[str]:
    """Mögliche Ziele; ``@history`` steht für jeden Zustand,
    aus dem eine Kante in den wartenden Zustand führt."""
    if transition.target != HISTORY:
        return {transition.target}
    return {
        t.source
        for t in flow.transitions
        if t.target == transition.source
    }


def reaching_final(flow: Flow) -> set[str]:
    """Zustände, von denen aus ein Ende erreichbar ist (rückwärts)."""
    reached = set(flow.final)
    changed = True
    while changed:
        changed = False
        for t in flow.transitions:
            if t.source not in reached and targets(flow, t) & reached:
                reached.add(t.source)
                changed = True
    return reached


def _check_end_reachable(flow: Flow, where: str) -> None:
    dead = sorted(set(flow.states) - reaching_final(flow))
    if dead:
        raise FlowError(
            f"{where}: Sackgasse ohne Weg zu {', '.join(flow.final)}: "
            f"{', '.join(dead)}"
        )


def _check_bindings(flow: Flow, where: str) -> None:
    for name, binding in flow.bindings.items():
        users = [
            s
            for s in flow.states.values()
            if any(op.do == name for op in s.operations)
        ]
        if not users:
            raise FlowError(f"{where}: op.{name}: ungenutzt")
        for state in users:
            events = {t.event for t in flow.outgoing(state.id)}
            missing = set(binding.emitted) - events
            if missing:
                raise FlowError(
                    f"{where}: op.{name}: Ereignis ohne Kante in "
                    f"{state.id}: {', '.join(sorted(missing))}"
                )
