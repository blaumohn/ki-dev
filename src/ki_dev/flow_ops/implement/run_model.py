"""Kompatibilität des alten Ablaufs mit den technischen Regionen.

Der alte Ablauf besitzt eigene Fehlerereignisse und laufweite Zähler.
Die gleichnamigen Ereignisse und Wächter aus run.toml gehören dagegen
zur offenen Operation. Ihr Namensraum bleibt hier getrennt, damit ein
Ablauffehler nach ``failed`` keine gelöschte Operation liest. Die
Ablaufkanten und ihre bisherigen Wiederholungsgrenzen bleiben erhalten.
"""

from __future__ import annotations

from copy import deepcopy

from ki_dev.flow_ops.implement.machine import (
    ImplementModel,
    Limits,
    MachineState,
)
from ki_dev.runner.limits import EMPTY_FLOW_SCHEMA, resolve
from ki_dev.runner.protocol import RUN_DOC as BASE_RUN_DOC
from ki_dev.runner.protocol import RunModel


def _run_doc() -> dict:
    doc = deepcopy(BASE_RUN_DOC)

    def separate(states: dict) -> None:
        for state in states.values():
            for edge in state.get("transitions", ()):
                if edge["event"] in {"process_error", "protocol_error"}:
                    edge["event"] = f"run.{edge['event']}"
                for key in ("cond", "unless"):
                    if edge.get(key) in {
                        "process_retries_left",
                        "protocol_attempts_left",
                    }:
                        edge[key] = f"run_{edge[key]}"
            separate(state.get("states", {}))

    separate(doc["states"])
    return doc


RUN_DOC = _run_doc()


class LaufModel(RunModel, ImplementModel):
    """Getrennte Grenzdaten und Wächter für Gerüst und alten Ablauf."""

    process_retries_left = ImplementModel.process_retries_left
    protocol_attempts_left = ImplementModel.protocol_attempts_left
    run_process_retries_left = RunModel.process_retries_left
    run_protocol_attempts_left = RunModel.protocol_attempts_left

    def __init__(
        self,
        pending: dict | None,
        state: MachineState,
        limits: Limits,
    ) -> None:
        RunModel.__init__(self, pending)
        self._load_flow(state, limits, frozenset())

    def _load_flow(
        self,
        state: MachineState,
        limits: Limits,
        facts: frozenset[str],
    ) -> None:
        ImplementModel.__init__(self, state, limits, facts)
        self.limits = resolve(
            {"run": {
                "process_retries": limits.process_retries,
                "protocol_attempts": limits.protocol_attempts,
            }},
            (), {}, EMPTY_FLOW_SCHEMA,
        )
