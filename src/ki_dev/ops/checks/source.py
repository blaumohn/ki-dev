"""Maßgebliche Konfiguration des Vorlaufs eines Aufrufs."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from ki_dev.ops.checks.preflight_config import (
    CONFIG_FILE,
    CONFIG_TABLE,
    DEFAULT_STAGE,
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


def command_specs(
    items: Sequence[Mapping], default_timeout_s: float,
) -> tuple[CommandSpec, ...] | None:
    """Prüfbefehle aus den Profileinträgen ``[[tests]]``; ``None`` bei
    leerer Liste (dann gilt die Projekttabelle)."""
    return tuple(
        CommandSpec(
            item["name"], tuple(item["argv"]),
            item.get("timeout_s", default_timeout_s),
            stage=item.get("stage", DEFAULT_STAGE),
            base_check=item.get("base_check", True),
        )
        for item in items
    ) or None
