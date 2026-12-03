"""Übergabetext für den Executor der Rolle eines Zustands."""

from __future__ import annotations

from collections.abc import Mapping

from ki_dev.adapter.contract import TurnExecutor
from ki_dev.flow.model import Flow
from ki_dev.handoff.rendering import Rendering
from ki_dev.run_store import RunStore
from ki_dev.runner.handoff import Handoff
from ki_dev.runner.recipient import relayed, subagents_locked
from ki_dev.runner.turns import recorded_turn_path


def handoff_text(
    rendering: Rendering,
    executors: Mapping[str | None, TurnExecutor],
    flow: Flow,
    store: RunStore,
    handoff: Handoff,
) -> str:
    """Übergabe des Zustands für den Executor seiner Rolle; ein Zustand
    ohne Übergabe gibt den leeren Text."""
    relay = relayed(executors, flow, handoff.state)
    locked = subagents_locked(executors, flow, handoff.state)
    return rendering.text(
        handoff.state, handoff.data,
        handoff.path or recorded_turn_path(flow, store.load_events()),
        handoff.attempt, guards=handoff.guards,
        relay=relay, subagents_locked=locked, renewed=handoff.renewed,
    ) or ""
