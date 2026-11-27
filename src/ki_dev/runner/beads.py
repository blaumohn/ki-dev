"""Beads-Einbindung aus Ablaufdaten, mit flüchtiger Lesekopie."""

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
        except BaseException as original:
            try:
                self._remove_copy()
            except OSError as exc:
                original.add_note(
                    f"Beads-Lesekopie nicht entfernt: {exc}"
                )
            raise
        else:
            self._remove_copy()
        finally:
            self._active = False

    def process(
        self,
        process: ContainerProcess,
        flow: Flow,
        state: str,
    ) -> ContainerProcess:
        access = beads_access(flow, state)
        if access == "none":
            return replace(process, beads_source=None)
        source = self._source()
        if access == "write":
            return replace(process, beads_source=source)
        return replace(process, beads_source=self._read_copy(source))

    def _read_copy(self, source: Path) -> Path:
        if not self._active:
            raise ValueError(
                "Beads-Lesekopie braucht einen aktiven Lauf"
            )
        self._remove_copy()
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self._temporary = TemporaryDirectory(
            prefix="beads-", dir=self.run_dir
        )
        destination = Path(self._temporary.name) / ".beads"
        copytree(source, destination)
        return destination

    def _remove_copy(self) -> None:
        if self._temporary is not None:
            self._temporary.cleanup()
            self._temporary = None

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


def beads_access(flow: Flow, state: str) -> str:
    """Beads-Recht der Übergabe in ``state``: none, read oder write."""
    return next(
        (
            flow.roles[operation.role]["beads"]
            if operation.role is not None else "none"
            for operation in flow.state(state).operations
            if operation.turn is not None
        ),
        "none",
    )
