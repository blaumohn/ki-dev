"""Kompakte Halt-Notiz des Gerüsts, ohne Paketwissen."""

from __future__ import annotations

import json
import shlex
from collections.abc import Mapping

from ki_dev.run_store import RunStore


def answer_examples(schema: dict) -> list[str]:
    """Erlaubte Ereignisse als direkt verwendbare JSON-Antworten."""
    event_schema = schema.get("properties", {}).get("event", {})
    return [
        json.dumps({"event": event}, ensure_ascii=True)
        for event in event_schema.get("enum", [])
    ]


def answers_in_halt(flow, state: str, status: str) -> bool:
    """Ob der Halt eine Antwort nach dem Schema des Zustands nimmt:
    jede offene Übergabe, im interaktiven Halt nur eine Übergabe ohne
    Rolle (Entscheidung des Menschen)."""
    if status == "awaiting_input":
        return True
    if status != "paused_interactive":
        return False
    turns = [op for op in flow.state(state).operations if op.turn]
    return bool(turns) and all(op.role is None for op in turns)


def build_handoff(
    store: RunStore,
    *,
    flow: str,
    state: str,
    status: str,
    reason: str | None,
    pending: str | None,
    data: Mapping[str, object],
) -> dict[str, object]:
    """Fortsetzung und Haltgrund, ohne Rollen oder Transkripte."""
    command = {
        "stopped": "resume",
        "awaiting_input": "resume",
        "uncertain": "reconcile",
        "paused_interactive": "resume",
        "waiting": "resume",
    }[status]
    next_command = shlex.join(
        ["ki-dev", "-f", flow, command, store.run_id]
    )
    if status == "uncertain":
        next_command += " --reconcile-result DATEI"
    if status in {"paused_interactive", "waiting", "awaiting_input"}:
        next_command += " --answer ANTWORT_JSON"
    handoff = {
        "run_id": store.run_id,
        "flow": flow,
        "state": state,
        "status": status,
        "reason": reason,
        "pending": pending,
        "next": next_command,
    }
    if data.get("escalation_detail"):
        handoff["escalation_detail"] = data["escalation_detail"]
    if data.get("bead_id"):
        handoff["bead_id"] = data["bead_id"]
    return handoff
