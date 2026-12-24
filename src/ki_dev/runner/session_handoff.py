"""Kompakte Halt-Notiz des Gerüsts, ohne Paketwissen."""

from __future__ import annotations

import json
import shlex
from collections.abc import Mapping

from ki_dev.flow.answer_choice import answer_effect, choose_answer
from ki_dev.flow.binding import BindingError, validate
from ki_dev.flow.contract import Flow
from ki_dev.flow.roles import addressed_to_human
from ki_dev.run_store import RunStore
from ki_dev.runner.limit_keys import names_profile_limit

_ESCALATION_ANSWER = {
    "type": "object",
    "required": ["event"],
    "properties": {"event": {"enum": ["answer"]}},
    "additionalProperties": False,
}


def _answer_examples(schema: dict) -> list[str]:
    """Erlaubte Ereignisse als direkt verwendbare JSON-Antworten; ein
    Feld, das das Schema für ein Ereignis verlangt, steht mit
    Platzhalter darin."""
    event_schema = schema.get("properties", {}).get("event", {})
    return [
        json.dumps(
            {"event": event}
            | dict.fromkeys(required_for(schema, event), "…"),
            ensure_ascii=True,
        )
        for event in event_schema.get("enum", [])
    ]


def required_for(schema: dict, event: str) -> list[str]:
    """Felder, die ``allOf``/``if``/``then`` für ``event`` verlangen."""
    return [
        name
        for rule in schema.get("allOf", [])
        if rule.get("if", {}).get("properties", {}).get("event", {})
        .get("const") == event
        for name in rule.get("then", {}).get("required", [])
        if name != "event"
    ]


def answer_commands(command: str, schema: dict) -> list[str]:
    base = shlex.split(command)
    return [
        shlex.join([*base[:-1], answer])
        for answer in _answer_examples(schema)
    ]


def answers_in_halt(flow, state: str, status: str) -> bool:
    """Ob der Halt eine Antwort nach dem Schema des Zustands nimmt:
    jede offene Übergabe, im interaktiven Halt nur eine Übergabe ohne
    Rolle (Entscheidung des Menschen)."""
    if status == "awaiting_input":
        return True
    if status != "paused_interactive":
        return False
    return addressed_to_human(flow, state)


def escalation_answer_schema(
    flow: Flow, state: str, status: str, reason: str | None,
    pending: dict | None,
) -> dict | None:
    """Vertrag für die Freigabe einer eskalierten Rollenübergabe."""
    if (
        status == "paused_interactive"
        and pending is None
        and reason is not None
        and reason.startswith("escalation.")
        and flow.candidates(state, "answer")
        and any(
            op.turn is not None and op.role is not None
            for op in flow.state(state).operations
        )
    ):
        return _ESCALATION_ANSWER
    return None


def validate_escalation_answer(
    raw: str | None, schema: dict, flow: Flow, state: str, model,
    run_id: str,
) -> None:
    where = f"Antwort in {state}"
    next_step = next_command(flow.name, run_id, "paused_interactive")
    (command,) = answer_commands(next_step, schema)
    hint = f"\nFortsetzen mit:\n{command}"
    if raw is None:
        raise ValueError(f"{where}.$: Antwort fehlt{hint}")
    if not raw.strip():
        raise ValueError(f"{where}.$: Antwort ist leer{hint}")
    event = _validate_answer(
        raw, schema, where, property_paths=True, hint=hint,
    )
    _check_answer_guards(flow, model, state, event, hint=hint)


def validate_state_answer(
    raw: str, schema: dict, flow: Flow, state: str, model,
) -> None:
    """Antwort vor schreibenden Wirkungen am Paketvertrag prüfen."""
    examples = ", ".join(_answer_examples(schema))
    hint = f"\nErlaubte Antworten: {examples}" if examples else ""
    event = _validate_answer(
        raw, schema, f"Antwort in {state}", property_paths=True,
        hint=hint,
    )
    _check_answer_guards(flow, model, state, event)


def _validate_answer(
    raw: str, schema: dict, where: str, *,
    property_paths: bool, hint: str,
) -> str:
    try:
        value = json.loads(raw, parse_constant=reject_json_constant)
    except ValueError as exc:
        raise ValueError(f"{where}.$: ungültiges JSON{hint}") from exc
    try:
        validate(value, schema, where, property_paths=property_paths)
    except BindingError as exc:
        raise BindingError(f"{exc}{hint}") from exc
    return str(value["event"])


def reject_json_constant(value: str) -> None:
    raise ValueError(f"Ungültige JSON-Konstante: {value}")


def _check_answer_guards(
    flow: Flow, model, state: str, event: str, *, hint: str = "",
) -> None:
    """Antworten abweisen, deren Kanten kein Wächter zulässt."""
    choice = choose_answer(
        flow, state, event, lambda name: bool(getattr(model, name)()),
        escalations=True,
    )
    if choice.transition is not None:
        return
    raise ValueError(
        f"Antwort in {state}: Ereignis {event} abgewiesen, "
        f"Wächter gilt nicht: {', '.join(choice.unmet)}{hint}"
    )


RESUMABLE = frozenset(
    {
        "running", "awaiting_input", "stopped", "context_paused",
        "quota_waiting",
    }
)
"""Zustände der Region ``halt``, in denen ``resume`` sie sendet."""

_UNCHANGED = {"uncertain": " --abandon-interrupted"}
"""Fortsetzung ohne Ergebnisdatei, wenn der Aufruf nichts änderte."""


def next_command(
    flow: str, run_id: str, status: str, *, unchanged: bool = False,
    retry: bool = False, profile: str | None = None,
) -> str:
    """Befehl, der einen Lauf in diesem Halt fortsetzt; einzige
    Abbildung von Halt auf Befehl. ``unchanged``: Befehl für einen
    abgebrochenen Aufruf ohne Änderung. ``retry``: belegter Ausfall
    vor dem Turn, Neuversuch ohne Antwort; ohne Beleg entscheidet
    auch in ``start_failed`` der Mensch. ``profile``: Fortsetzen
    mit diesem (geänderten) Profil."""
    words = ["ki-dev", "-f", flow, "resume", run_id]
    if profile is not None:
        words += ["--profile", profile]
    command = shlex.join(words)
    if retry and status in {"paused_interactive", "start_failed"}:
        return command
    suffix = _UNCHANGED[status] if unchanged else {
        "stopped": "",
        "context_paused": "",
        "quota_waiting": "",
        "aborted": "",
        "awaiting_input": " --answer ANTWORT_JSON",
        "uncertain": " --reconcile-result DATEI",
        "paused_interactive": " --answer ANTWORT_JSON",
        "start_failed": " --answer ANTWORT_JSON",
        "waiting": " --answer ANTWORT_JSON",
    }[status]
    return command + suffix


def held_guards(flow: Flow, model) -> frozenset[str]:
    """Wächter des Ablaufs, die am Laufmodell gelten; die Laufdaten
    bleiben unverändert."""
    names = {
        name.removeprefix("!")
        for transition in flow.transitions
        for name in transition.cond
    } | set(flow.vocabulary.guards)
    return frozenset(
        name for name in names if bool(getattr(model, name)())
    )


def renewed_keys(model) -> dict[str, str]:
    """Rolle → Schlüssel der seit ihrer Pause geltenden Sitzung."""
    return {
        role: str(pause["session"])
        for role, pause in model.context_pauses.items()
    }


def answer_effects(
    flow: Flow, state: str, schema: dict, model, bead: str | None,
) -> dict[str, str]:
    """Wirkung je Ereignis des Antwortschemas, in dessen Reihenfolge."""
    held = held_guards(flow, model)
    event_schema = schema.get("properties", {}).get("event", {})
    events = event_schema.get("enum", [])
    return {
        event: answer_effect(
            choose_answer(
                flow, state, event, held.__contains__,
                escalations=False,
            ),
            bead,
        )
        for event in events
    }


def build_handoff(
    store: RunStore,
    *,
    flow: str,
    state: str,
    status: str,
    reason: str | None,
    pending: str | None,
    data: Mapping[str, object],
    retry: bool = False,
) -> dict[str, object]:
    """Fortsetzung und Haltgrund, ohne Rollen oder Transkripte. Hält
    ein gestoppter Lauf an einer Profilgrenze, nennt ``next_profile``
    das Fortsetzen mit geändertem Profil."""
    handoff = {
        "run_id": store.run_id,
        "flow": flow,
        "state": state,
        "status": status,
        "reason": reason,
        "pending": pending,
        "next": next_command(flow, store.run_id, status, retry=retry),
    }
    if status in _UNCHANGED:
        handoff["next_unchanged"] = next_command(
            flow, store.run_id, status, unchanged=True
        )
    if status == "stopped" and names_profile_limit(reason):
        handoff["next_profile"] = next_command(
            flow, store.run_id, status, profile=_profile_path(data),
        )
    if data.get("escalation_detail"):
        handoff["escalation_detail"] = data["escalation_detail"]
    if data.get("bead_id"):
        handoff["bead_id"] = data["bead_id"]
    return handoff


def _profile_path(data: Mapping[str, object]) -> str:
    """Profilpfad des Laufs; ``PFAD`` nur für einen Lauf ohne
    Profil in den Daten (Start ohne ``ki-dev start``)."""
    if "profile" not in data:
        return "PFAD"
    return str(data["profile"]["path"])
