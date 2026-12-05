"""Ablauf mit zwei Phasen: ``materialize`` mit nachgestellter Phase
``cut``."""

from __future__ import annotations

import copy

from ki_dev.flow.model import parse_flow, read_raw, with_pattern_catalog

OWN_ROLES = {"worker": "cutter", "review": "cut_review"}


def two_phase_raw(own_roles: bool = False) -> dict:
    """``materialize --next--> cut --next--> finished``; ``cut`` ist
    eine Kopie der ersten Phase, mit ``own_roles`` unter den Rollen
    ``cutter``/``cut_review``."""
    raw = copy.deepcopy(with_pattern_catalog(read_raw("materialize")))
    first = raw["phase"][0]
    second = copy.deepcopy(first)
    first["next"] = "cut"
    second.update(id="cut", next="finished")
    if own_roles:
        for role, own in OWN_ROLES.items():
            raw["roles"][own] = copy.deepcopy(raw["roles"][role])
        second["role"] = {
            local: OWN_ROLES[role]
            for local, role in second["role"].items()
        }
    raw["phase"].append(second)
    return raw


def two_phase_flow(**kwargs):
    """Der geladene Testablauf (echter Lader, keine Attrappe)."""
    return parse_flow(two_phase_raw(**kwargs))
