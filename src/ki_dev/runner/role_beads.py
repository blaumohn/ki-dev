"""Beads-Zugriff, den die Rollen eines Ablaufs deklarieren."""

from __future__ import annotations

from ki_dev.flow.model import Flow


def any_role_uses_beads(flow: Flow) -> bool:
    """Eine Rolle liest oder schreibt Beads."""
    return any(role["beads"] != "none" for role in flow.roles.values())


def any_role_writes_beads(flow: Flow) -> bool:
    return any(role["beads"] == "write" for role in flow.roles.values())
