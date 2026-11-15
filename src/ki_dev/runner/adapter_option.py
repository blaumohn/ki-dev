"""Executor-Ersatz an der CLI-Grenze, ohne Paketrollennamen."""

from dataclasses import replace
from typing import Annotated

import typer

from ki_dev.adapter import manual, mock
from ki_dev.adapter.registry import executor_specs
from ki_dev.runner.profile import Profile, ProfileError

ADAPTER = Annotated[
    list[str] | None,
    typer.Option(
        "--adapter", metavar="[ROLLE=]NAME",
        help="Executor ohne Sitzungsangaben ersetzen (wiederholbar).",
    ),
]


def resolve(values: list[str], roles) -> dict[str, str]:
    """Katalognamen und Profilrollen prüfen."""
    allowed = {
        name for name, spec in executor_specs().items()
        if spec.transport in (manual.CONSOLE, manual.INBOX, mock.NAME)
    }
    result = {}
    for value in values:
        role, sep, name = value.partition("=")
        if not sep:
            name = role
        elif role not in roles:
            raise ProfileError(
                "--adapter: erlaubte Rollen: "
                + ", ".join(sorted(roles))
            )
        if name not in allowed:
            raise ProfileError(
                "--adapter: erlaubte Werte: "
                + ", ".join(sorted(allowed))
                + "; Agenten im Profil konfigurieren"
            )
        result.update(dict.fromkeys([role] if sep else roles, name))
    return result


def apply(profile: Profile, overrides: dict[str, str]) -> Profile:
    """Ausführungsfelder ersetzen, Grenzen der Rolle beibehalten."""
    roles = {name: dict(value) for name, value in profile.roles.items()}
    for role, name in overrides.items():
        value = roles[role]
        # Antworten und Dateiwirkung gehören nur zum Mock-Transport.
        fields = {
            "executor", "timeout_s", *profile.limits["role"][role],
        }
        if name == value["executor"]:
            continue
        roles[role] = {
            key: item for key, item in value.items() if key in fields
        }
        roles[role]["executor"] = name
    return replace(profile, roles=roles)

