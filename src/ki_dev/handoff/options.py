"""Optionsprüfung für den Vorlauf bei ``ki-dev -f ABLAUF resume``."""

from __future__ import annotations

from typing import NamedTuple

from ki_dev.handoff.exits import fail
from ki_dev.ops.checks.options import (
    PreflightOptionError,
    parse_preflight_args,
    parse_preflight_skip,
)


class PreflightValues(NamedTuple):
    """Rohangaben von --preflight-args/--preflight-skip."""

    args: list[str]
    skip: list[str]

    def __bool__(self) -> bool:
        return bool(self.args or self.skip)

class PreflightRequest(NamedTuple):
    """Geprüfte Vorlauf-Optionen: Zusatzargumente, Auslassungen und
    höchstens gleichzeitige Prüfungen (Profil ``[preflight]``)."""

    extra: dict[str, tuple[str, ...]]
    skip: dict[str, str]
    parallel: int

# Die manuelle Übergabe hat kein Profil, aus dem ``parallel`` käme;
# sie führt die Prüfungen ausdrücklich nacheinander aus.
NO_PREFLIGHT_OPTIONS = PreflightRequest({}, {}, parallel=1)

def preflight_request(
    options: PreflightValues, preflight: bool
) -> tuple[dict[str, tuple[str, ...]], dict[str, str]]:
    """--preflight-args/--preflight-skip vor jedem Lesen prüfen; sie
    gelten nur für einen Ablauf, der den Vorlauf bindet
    (``preflight``). Liefert Zusatzargumente und Auslassungen."""
    if not options:
        return {}, {}
    if not preflight:
        fail(
            "--preflight-args/--preflight-skip gelten nur für einen "
            "Ablauf mit Vorlauf (checks.preflight)",
            code=2,
        )
    try:
        return (
            parse_preflight_args(options.args),
            parse_preflight_skip(options.skip),
        )
    except PreflightOptionError as exc:
        fail(f"Aufruf ungültig: {exc}", code=2)
