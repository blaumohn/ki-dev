"""Git-Aufruf und gemeinsamer Finalisierungsfehler."""

import subprocess
from pathlib import Path

from ki_dev.deltas import HOST_GIT
from ki_dev.flow.binding import OperationFailure


class FinalizationFailure(OperationFailure):
    """Eine deterministische Abschlussbedingung ist nicht erfuellt."""


class BeadsDrift(ValueError):
    """Ein geänderter Beads-Stand braucht eine Bestätigung."""


def _git(
    repo: Path, *args: str, env: dict[str, str] | None = None
) -> str:
    completed = subprocess.run(
        [*HOST_GIT, "-C", str(repo), *args],
        text=True,
        capture_output=True,
        check=False,
        env=env,
    )
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip()
        raise FinalizationFailure(
            f"Git-Aufruf fehlgeschlagen ({' '.join(args)}): {detail}"
        )
    return completed.stdout.strip()


def _text(value: dict[str, object], name: str) -> str:
    item = value.get(name)
    if not isinstance(item, str) or not item:
        raise FinalizationFailure(f"Finalisierungsnachweis ohne {name}")
    return item


def _require_clean(repo: Path, label: str) -> None:
    if _git(repo, "status", "--porcelain=v1", "--untracked-files=all"):
        raise FinalizationFailure(
            f"{label} enthaelt fremde Aenderungen"
        )
