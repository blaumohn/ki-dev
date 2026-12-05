"""Kanten der flachen Ablauftabelle als Vertragsobjekte lesen."""

from __future__ import annotations

from ki_dev.flow.contract import Transition, Turn
from ki_dev.flow.origins import inputs_of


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
