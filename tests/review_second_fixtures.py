"""Ablauf mit zweitem Review-Zustand: Testmuster."""

from __future__ import annotations

import copy

from ki_dev.flow.model import parse_flow, read_raw, with_pattern_catalog


def second_raw(
    origins: object = ("review", "second"),
    decision: object | None = None,
) -> dict:
    """Ablauf ``map`` mit dem Muster ``write_two_reviews``: nach
    ``review`` folgt ``second``; ``second`` trägt dieselben Kanten wie
    ``review``. ``origins`` ist die Herkunft von ``verdict`` in
    correction, ``decision`` die in decision (sonst ``origins``)."""
    raw = copy.deepcopy(with_pattern_catalog(read_raw("map")))
    core = raw["pattern"]["review_core"]["transition"]
    cloned = [
        {**edge, "source": "second"}
        for edge in core
        if edge["source"] == "review"
    ]
    raw["pattern"]["write_two_reviews"] = {
        "extends": "write_review",
        "state": [{
            "local": "second", "kind": "review",
            "actor": "Review-Agent", "operation": [{"do": "turn"}],
        }],
        "transition": [
            {
                "source": "review", "event": "PASS",
                "target": "second", "actions": ["note_verdict"],
            },
            {
                "source": "second", "event": "PASS",
                "target": "@next", "actions": ["note_verdict"],
                "template": "decision-other",
                "context": [{"use": "next_steps"}],
            },
            *cloned,
        ],
    }
    phase = raw["phase"][0]
    phase["use"] = "write_two_reviews"
    for table in ("template", "context", "role", "require", "actor"):
        phase[table]["second"] = phase[table]["review"]
    phase["input"] = {
        "correction": {"verdict": _listed(origins)},
        "decision": {"verdict": _listed(
            origins if decision is None else decision
        )},
    }
    return raw


def second_flow(**kwargs):
    """Der geladene Testablauf (echter Lader, keine Attrappe)."""
    return parse_flow(second_raw(**kwargs))


def _listed(origin: object) -> object:
    return list(origin) if isinstance(origin, tuple) else origin
