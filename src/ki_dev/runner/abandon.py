"""Abgebrochenen Aufruf ohne Änderung fortsetzen.

Bricht der Prozess eines Agentenaufrufs ab, hält der Lauf in
``uncertain``; ebenso vor dem nächsten Aufruf, wenn der letzte Aufruf
der offenen Operation mit unbekanntem Verbrauch endete (etwa nach
Zeitablauf). Auf ausdrückliche Anweisung des Menschen
(``resume RUN --abandon-interrupted``) vergleicht ki-dev den
Arbeitsbaum mit der Basis bei Aufrufbeginn
(:mod:`ki_dev.runner.worktree_base`), bei einer Beads-Schreibrolle auch
den Beads-Stand. Ist nichts geändert, wird der Aufruf verbucht (ein
ungemessener ohne Buchung, ein Claude-Aufruf mit ``max_budget_usd``
seiner Rolle als Obergrenze) und beginnt erneut. Sonst bleibt der Lauf
unverändert in ``uncertain``; es gilt ``--reconcile-result``.
"""

from pathlib import Path

from ki_dev.deltas import (
    DeltaCommandError,
    capture_beads_ref,
    capture_worktree_ref,
)
from ki_dev.flow.binding import validate
from ki_dev.run_store import RunStoreError
from ki_dev.runner.beads import beads_access
from ki_dev.runner.beads_base import data_base, load_beads_turn
from ki_dev.runner.call_schema import role_of
from ki_dev.runner.worktree_base import WorktreeBase

_RECONCILE = "Ergebnis abgleichen mit --reconcile-result DATEI"
_BASE = {
    "type": "object",
    "required": ["head", "tree"],
    "properties": {
        "head": {"type": "string", "minLength": 1},
        "tree": {"type": "string", "minLength": 1},
    },
}


def abandon_interrupted(workdir: Path):
    """Fortsetzung für :meth:`PackageRunner.abandon`: prüfen, buchen,
    ``abandon`` senden und weiterfahren."""

    def proceed(runner) -> dict:
        pending = runner.model.pending
        if runner.status != "uncertain" or pending is None:
            raise RunStoreError("Lauf wartet nicht auf einen Abgleich")
        changed = changed_parts(runner, str(pending["id"]), workdir)
        if changed:
            raise RunStoreError(
                "Seit Aufrufbeginn geändert: " + ", ".join(changed)
                + f"; {_RECONCILE}"
            )
        runner.effects.abandon_call(pending, upper_bound(runner))
        runner._send("abandon", unchanged=True)
        runner._save()
        return runner._drive()

    return proceed


def changed_parts(runner, operation: str, workdir: Path) -> list[str]:
    """Geänderte Teile (``head``, ``tree``, ``beads``) seit Beginn der
    Operation; ohne Basis ein Fehler, keine Ersatzbasis."""
    base = WorktreeBase(workdir, runner.store).load(operation)
    if base is None:
        if role_of(runner.flow, runner.state) is None:
            raise RunStoreError(
                f"{operation}: Operation ohne Agentenaufruf hat keine "
                f"Arbeitsbaum-Basis; {_RECONCILE}"
            )
        raise RunStoreError(
            f"{operation}: Arbeitsbaum-Basis fehlt (Lauf vor "
            f"ki-dev-ablauf-n938.2); {_RECONCILE}"
        )
    validate(base, _BASE, f"worktree-turns/{operation}")
    beads = (beads_access(runner.flow, runner.state) == "write"
             and data_base(runner.data) is not None)
    start = load_beads_turn(runner.store, operation) if beads else None
    if beads and start is None:
        raise RunStoreError(
            f"{operation}: Beads-Basis fehlt; {_RECONCILE}"
        )
    try:
        now = capture_worktree_ref(workdir)
        changed = [name for name in ("head", "tree")
                   if base[name] != now[name]]
        if start is not None and (
            capture_beads_ref(workdir).value != start.value
        ):
            changed.append("beads")
    except DeltaCommandError as exc:
        raise RunStoreError(f"Stand nicht erfassbar: {exc}") from exc
    return changed


def upper_bound(runner) -> float | None:
    """``max_budget_usd`` der Rolle des Zustands; ohne Rolle keine."""
    role = role_of(runner.flow, runner.state)
    if role is None:
        return None
    return runner.model.limits["role"][role]["max_budget_usd"]
