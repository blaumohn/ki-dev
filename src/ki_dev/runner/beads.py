"""Beads-Einbindung aus Ablaufdaten, mit flüchtiger Lesekopie."""

import sys
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory

from ki_dev.adapter.executors.container import ContainerProcess
from ki_dev.adapter.executors.contract import TurnStatus
from ki_dev.adapter.executors.process import run_cli_turn
from ki_dev.deltas import HOST_GIT
from ki_dev.flow.model import Flow


@dataclass
class BeadsMount:
    workdir: Path
    run_dir: Path
    _copy: Path | None = field(default=None, init=False)
    _temporary: TemporaryDirectory | None = field(
        default=None, init=False
    )
    _active: bool = field(default=False, init=False)

    @contextmanager
    def scope(self):
        """Kopie auch bei Halt, Prozessfehler und Abbruch entfernen."""
        self._active = True
        try:
            yield
        finally:
            self._active = False
            self._copy = None
            temporary, self._temporary = self._temporary, None
            if temporary is not None:
                original = sys.exception()
                try:
                    temporary.cleanup()
                except OSError as exc:
                    if original is None:
                        raise
                    original.add_note(
                        f"Beads-Lesekopie nicht entfernt: {exc}"
                    )

    def process(
        self,
        process: ContainerProcess,
        flow: Flow,
        state: str,
    ) -> ContainerProcess:
        access = next(
            (
                flow.roles[operation.role]["beads"]
                if operation.role is not None else "none"
                for operation in flow.state(state).operations
                if operation.turn is not None
            ),
            "none",
        )
        if access == "none":
            return replace(process, beads_source=None)
        source = self._source()
        if access == "write":
            return replace(process, beads_source=source)
        if not self._active:
            raise ValueError(
                "Beads-Lesekopie braucht einen aktiven Lauf"
            )
        if self._copy is None:
            self.run_dir.mkdir(parents=True, exist_ok=True)
            self._temporary = TemporaryDirectory(
                prefix="beads-",
                dir=self.run_dir,
            )
            self._copy = Path(self._temporary.name) / ".beads"
            copytree(source, self._copy)
        return replace(process, beads_source=self._copy)

    def _source(self) -> Path:
        result = run_cli_turn(
            [
                *HOST_GIT,
                "rev-parse",
                "--path-format=absolute",
                "--git-common-dir",
            ],
            stdin="", cwd=self.workdir, timeout_s=10.0,
        )
        if result.status is not TurnStatus.OK:
            raise ValueError(
                f"Beads-Quelle nicht ermittelt: {result.status.value}"
            )
        source = Path(result.stdout.strip()).parent / ".beads"
        if not source.is_dir():
            raise ValueError("Beads-Zugriff angefordert, .beads fehlt")
        return source
