"""Worktree-Zugriff aus Ablaufdaten; ``none`` ohne Einbindung des Laufs.

Eine Rolle mit ``worktree = "none"`` sieht im Container weder den
Arbeitsordner noch Referenzen, Mount-Dateien oder Beads des Laufs. Jeder
Aufruf bekommt einen frischen Ordner im Laufordner, damit kein Aufruf
etwas für den nächsten hinterlassen kann; die Ordner bleiben als
Nachweis liegen.
"""

from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path

from ki_dev.adapter.executors.container import ContainerProcess
from ki_dev.flow.model import Flow

EMPTY_WORKDIRS = "empty-workdir"
# Executoren, deren Agent einen Prozess mit Dateizugriff startet; ohne
# Container hielte sie nichts vom Arbeitsordner fern (gic1).
_PROCESS_EXECUTORS = frozenset({"claude", "codex"})


def worktree_access(flow: Flow, state: str) -> str | None:
    """Worktree-Recht der Übergabe in ``state``; ``None`` ohne Rolle."""
    return next(
        (
            flow.roles[operation.role]["worktree"]
            if operation.role is not None else None
            for operation in flow.state(state).operations
            if operation.turn is not None
        ),
        None,
    )


def empty_process(
    process: ContainerProcess, run_dir: Path, operation: str
) -> ContainerProcess:
    """Prozess dieses Aufrufs in ``RUN_DIR/empty-workdir/OPERATION-N``.

    ``N`` ist die nächste freie Zahl ab 1; ein erneuter Dispatch
    derselben Operation erhält so einen neuen Ordner.
    """
    parent = run_dir / EMPTY_WORKDIRS
    parent.mkdir(parents=True, exist_ok=True)
    number = 1
    while True:
        workdir = parent / f"{operation}-{number}"
        try:
            workdir.mkdir()
        except FileExistsError:
            number += 1
            continue
        return replace(
            process, empty_workdir=workdir.resolve(), beads_source=None
        )


def check_no_worktree_roles(
    flow: Flow,
    profile_roles: Mapping[str, Mapping[str, object]],
    container: Mapping[str, object] | None,
) -> None:
    """Rolle mit ``worktree = "none"`` braucht für Agenten-Executoren
    ``[container]``; sonst ``ValueError`` mit Rollennamen."""
    if container is not None:
        return
    for role in sorted(flow.roles.keys() & profile_roles.keys()):
        if flow.roles[role]["worktree"] != "none":
            continue
        executor = profile_roles[role]["executor"]
        if executor in _PROCESS_EXECUTORS:
            raise ValueError(
                f"{role}: worktree = \"none\" mit Executor {executor} "
                "verlangt [container] im Profil"
            )
