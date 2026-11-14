"""Kompakte Halt-Notiz des Gerüsts, ohne Paketwissen."""

from __future__ import annotations

import shlex
from collections.abc import Mapping

from ki_dev.run_store import RunStore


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
