"""Rollendeklarationen und ihre Auflösung im Ablauf."""

from collections.abc import Mapping

from ki_dev.flow.contract import FlowError

ROLES_SCHEMA = {
    "type": "object",
    "propertyNames": {"pattern": r"^[A-Za-z_]+$"},
    "additionalProperties": {
        "type": "object",
        "required": ["beads", "worktree"],
        "additionalProperties": False,
        "properties": {
            "beads": {"enum": ["none", "read", "write"]},
            "worktree": {"enum": ["read", "write"]},
            "purpose": {"enum": ["implementation", "review"]},
        },
    },
}


def resolve_role(
    name: str | None,
    roles: Mapping[str, Mapping[str, str]],
    where: str,
) -> str | None:
    if name is not None and name not in roles:
        raise FlowError(f"{where}: unbekannte Rolle {name}")
    return name
