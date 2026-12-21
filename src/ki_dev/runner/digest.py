"""Fingerabdruck des Ablaufs und Hilfen für seine Struktur."""

import hashlib
import json
from dataclasses import asdict

from ki_dev.flow.model import Flow
from ki_dev.runner.protocol import RUN_DOC


def flow_digest(flow: Flow) -> str:
    """Fingerabdruck von Ablauf und Lauf-Maschine: ändert er sich,
    passt ein gespeicherter Lauf nicht mehr."""
    document = asdict(flow)
    document.pop("edges")
    # Der Ort des Pakets gehört nicht zum Ablauf (verschiebbar).
    document.pop("root")
    # Zustände ohne Antwortschema oder Fragen behalten ihren
    # Fingerabdruck.
    for state in document["states"].values():
        for name in ("answer_schema", "halt_questions"):
            if state[name] is None:
                state.pop(name)
    # Bindungen ohne Parameter behalten ihren Fingerabdruck.
    for binding in document["bindings"].values():
        if not binding["params"]:
            binding.pop("params")
    encoded = json.dumps([document, RUN_DOC], sort_keys=True)
    return hashlib.sha256(encoded.encode()).hexdigest()


def _walk(states):
    for sid, item in states.items():
        yield sid, item
        yield from _walk(item.get("states", {}))


def _names(value):
    if value is None:
        return []
    return value if isinstance(value, list) else [value]
