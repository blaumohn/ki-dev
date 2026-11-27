"""Arbeitsbaum-Basis zu Beginn eines Agentenaufrufs.

Vor dem ersten ``start`` einer Übergabe mit Rolle hält der Ausführer
``HEAD`` und den Baum-Hash des Arbeitsbaums fest (``.gitignore`` gilt).
Nach einem Abbruch vergleicht ki-dev-ablauf-n938.3 damit, ob der Aufruf
etwas geändert hat. Die Basis ist je Operation einmalig: eine
Wiederholung lässt sie stehen. Scheitert die Erfassung, wird der
:class:`~ki_dev.deltas.DeltaCommandError` wie in ``beads_base`` zu
einem :class:`~ki_dev.run_store.RunStoreError`: der Lauf hält mit
``failed``, der Aufruf startet nicht; eine Ersatzbasis gibt es nicht.
"""

from dataclasses import dataclass
from pathlib import Path

from ki_dev.deltas import DeltaCommandError, capture_worktree_ref
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner.handoff import Handoff

MEDIUM = "worktree"
"""Ablage im Laufordner: ``worktree-turns/OPERATION.json``."""


@dataclass(frozen=True)
class WorktreeBase:
    """Basis je Operation erfassen, einmalig ablegen und lesen."""

    workdir: Path
    store: RunStore

    def turn_started(self, handoff: Handoff) -> None:
        """Die Basis vor dem ersten Start der Operation festhalten."""
        if handoff.operation is None:
            raise RunStoreError(
                f"{handoff.state}: Übergabe ohne Operationskennung"
            )
        operation = str(handoff.operation)
        if self.load(operation) is not None:
            return
        try:
            base = capture_worktree_ref(self.workdir)
        except DeltaCommandError as exc:
            raise RunStoreError(
                "Arbeitsbaum-Stand nicht erfassbar: "
                f"{handoff.state}: {exc}"
            ) from exc
        self.store.write_turn_base(MEDIUM, operation, base)

    def load(self, operation_id: str) -> object | None:
        """Gespeicherte Basis der Operation; ``None``, wenn keine."""
        return self.store.load_turn_base(MEDIUM, operation_id)
