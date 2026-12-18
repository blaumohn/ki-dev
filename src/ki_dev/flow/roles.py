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
            # Begründung, warum das Ergebnis dieses Prüfers nichts
            # auslöst; schaltet die Warnung „Prüfer ohne Folge“ ab.
            "without_consequence": {
                "type": "string",
                "minLength": 1,
                "pattern": r"\S",
            },
        },
        "if": {"required": ["without_consequence"]},
        "then": {
            "required": ["purpose"],
            "properties": {"purpose": {"const": "review"}},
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
