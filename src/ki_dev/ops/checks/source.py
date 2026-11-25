"""Maßgebliche Konfiguration des Vorlaufs eines Aufrufs."""

from dataclasses import dataclass
from pathlib import Path

from ki_dev.ops.checks.preflight_config import (
    CONFIG_FILE,
    CONFIG_TABLE,
    CommandSpec,
    PreflightConfig,
    load_preflight_config,
)


@dataclass(frozen=True)
class ResolvedPreflight:
    source: str
    config: PreflightConfig


def resolve_preflight(
    workdir: Path, profile_checks: tuple[CommandSpec, ...] | None,
) -> ResolvedPreflight:
    if profile_checks is not None:
        return ResolvedPreflight(
            "`[[tests]]` im Profil",
            PreflightConfig((), profile_checks),
        )
    return ResolvedPreflight(
        f"`[{CONFIG_TABLE}.checks]` in `{CONFIG_FILE}`",
        load_preflight_config(workdir),
    )
