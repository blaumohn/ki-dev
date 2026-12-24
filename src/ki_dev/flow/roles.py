"""Rollendeklarationen und ihre Auflösung im Ablauf."""

from collections.abc import Mapping

from ki_dev.flow.contract import Flow, FlowError, Operation

ROLES_SCHEMA = {
    "type": "object",
    "propertyNames": {"pattern": r"^[A-Za-z_]+$"},
    "additionalProperties": {
        "type": "object",
        "required": ["beads", "worktree"],
        "additionalProperties": False,
        "properties": {
            "beads": {"enum": ["none", "read", "write"]},
            # none: der Container der Rolle bindet nichts aus dem Lauf
            # ein (runner/role_worktree.py).
            "worktree": {"enum": ["none", "read", "write"]},
            "purpose": {"enum": ["implementation", "review"]},
            # Begründung, warum das Ergebnis dieses Prüfers nichts
            # auslöst; schaltet die Warnung „Prüfer ohne Folge“ ab.
            "without_consequence": {
                "type": "string",
                "minLength": 1,
                "pattern": r"\S",
            },
        },
        "allOf": [
            {
                "if": {"required": ["without_consequence"]},
                "then": {
                    "required": ["purpose"],
                    "properties": {"purpose": {"const": "review"}},
                },
            },
            {
                "if": {"properties": {"worktree": {"const": "none"}}},
                "then": {"properties": {"beads": {"const": "none"}}},
            },
        ],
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


def role_of(flow: Flow, state: str) -> str | None:
    """Rolle der Übergabe in ``state`` (``None``: keine Rolle, etwa
    eine Entscheidung des Menschen)."""
    turns = _turn_operations(flow, state)
    return turns[0].role if turns else None


def addressed_to_human(flow: Flow, state: str) -> bool:
    """Die Übergabe in ``state`` geht an den Menschen selbst: der
    Zustand hat eine Übergabe, aber keine Rolle (Entscheidung des
    Menschen). Ein Zustand ohne Übergabe geht an niemanden."""
    turns = _turn_operations(flow, state)
    return bool(turns) and turns[0].role is None


def _turn_operations(flow: Flow, state: str) -> list[Operation]:
    return [
        operation for operation in flow.state(state).operations
        if operation.turn is not None
    ]
