"""Git-Aufruf und gemeinsamer Finalisierungsfehler."""

import subprocess
from pathlib import Path

from plumbum import ProcessExecutionError, ProcessTimedOut, local

from ki_dev.deltas import HOST_GIT
from ki_dev.flow.binding import OperationFailure

REVIEW_CHECKPOINT_MESSAGE = "ki-dev: Review-Arbeitsstand"

_GIT_TIMEOUT_S = 60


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


def _run_git(
    repo: Path, args: tuple[str, ...]
) -> tuple[int, str, str]:
    """Git mit erwarteten Exitcodes 0 und 1; alles andere ist ein
    sichtbarer Fehler."""
    git = local[HOST_GIT[0]][list(HOST_GIT[1:])]
    try:
        return git["-C", str(repo), *args].run(
            retcode=(0, 1), timeout=_GIT_TIMEOUT_S,
        )
    except ProcessTimedOut as exc:
        raise FinalizationFailure(
            f"git {args[0]}: Zeitgrenze {_GIT_TIMEOUT_S} s"
        ) from exc
    except ProcessExecutionError as exc:
        raise FinalizationFailure(
            f"git {args[0]}: Exit {exc.retcode}"
        ) from exc
    except OSError as exc:
        raise FinalizationFailure(
            f"git {args[0]} nicht startbar: {exc.strerror}"
        ) from exc


def _is_ancestor(repo: Path, older: str, newer: str) -> bool:
    """Exit 1 ist der Befund „kein Vorfahre“; jeder andere Fehler
    bleibt ein Fehler der Finalisierung."""
    code, _, _ = _run_git(
        repo, ("merge-base", "--is-ancestor", older, newer),
    )
    return code == 0
