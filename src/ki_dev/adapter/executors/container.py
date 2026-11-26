"""Prozesslauf im Agent-Container: ``agent-container run CLI ARGS``.

Liegt unter dem Executor: Adapter und Prüfbefehle bauen ihren Aufruf
wie sonst, nur der Prozessstart setzt den Launcher davor. Der Launcher
bindet den Worktree ``cwd`` ein.
"""

from __future__ import annotations

import os
import sys
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import ClassVar
from uuid import uuid4

from ki_dev.deltas import HOST_GIT, run_command
from ki_dev.tool_versions import image_tag

from .contract import TurnResult, TurnStatus
from .process import DEFAULT_TIMEOUT_S, run_cli_turn

STOP_TIMEOUT_S = 30.0
# Unterordner des Git-Verzeichnisses für Dateien eines Aufrufs.
CALL_FILES = "ki-dev-calls"


def default_launcher() -> Path:
    """Der Launcher, den ``make setup-runtime`` installiert."""
    configured = os.environ.get("XDG_DATA_HOME", "")
    data_home = (
        Path(configured)
        if os.path.isabs(configured)
        else Path.home() / ".local/share"
    )
    return data_home / "ki-dev/agent-container/scripts/agent-container"


@dataclass(frozen=True)
class ContainerProcess:
    """Gleiche Signatur wie :func:`run_cli_turn`, Lauf im Container.

    ``env`` enthält nur die Werte des Aufrufs: Die Host-Umgebung gehört
    nicht in den Container. Der Name je Aufruf erlaubt das Entfernen,
    wenn der Docker-Client stirbt, der Container aber weiterliefe.
    """

    version_probe_timeout_s: ClassVar[float] = 60.0

    launcher: Path
    references: tuple[Path, ...] = ()
    beads_source: Path | None = None
    worktree_readonly: bool = False
    _visibility: dict[Path, TurnResult | None] = field(
        default_factory=dict, init=False, compare=False, repr=False
    )

    def __call__(
        self,
        argv: list[str],
        *,
        stdin: str,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        cwd: Path | None = None,
        env: dict[str, str] | None = None,
    ) -> TurnResult:
        if cwd is None:
            raise ValueError("Lauf im Container braucht ein workdir")
        cwd = cwd.resolve()
        start = time.monotonic()
        if cwd not in self._visibility:
            problem = self._check_workdir(cwd, timeout_s, env or {})
            if problem is not None:
                return problem
        problem = self._visibility[cwd]
        if problem is not None:
            return problem
        remaining = timeout_s - (time.monotonic() - start)
        if remaining <= 0:
            return TurnResult(
                TurnStatus.TIMEOUT, None, "", "", (), timeout_s,
                "Sichtbarkeitsprüfung hat die Zeitgrenze verbraucht",
            )
        return self._run(argv, stdin, remaining, cwd, env or {})

    def _check_workdir(
        self, cwd: Path, timeout_s: float, env: dict[str, str]
    ) -> TurnResult | None:
        marker = cwd / f".ki-dev-visible-{uuid4().hex}"
        try:
            with marker.open("x", encoding="utf-8"):
                pass
        except OSError as exc:
            return TurnResult(
                TurnStatus.START_ERROR, None, "", "", (), 0.0,
                f"Sichtbarkeitsprüfung für {cwd} fehlgeschlagen: {exc}",
            )
        try:
            result = self._run(
                ["test", "-f", str(marker)], "", timeout_s, cwd, env
            )
        finally:
            original = sys.exception()
            try:
                marker.unlink()
            except OSError as exc:
                if original is None:
                    raise
                original.add_note(f"Marker nicht entfernt: {exc}")
        if result.status is TurnStatus.OK:
            self._visibility[cwd] = None
            return None
        if result.status is TurnStatus.NONZERO_EXIT and (
            (result.exit_code == 1 and not result.stderr.strip()) or (
                result.exit_code == 125
                and "ist im Container nicht nutzbar" in result.stderr
            )
        ):
            result = replace(
                result, status=TurnStatus.START_ERROR,
                error=(
                    f"Arbeitsordner {cwd} ist im Container nicht "
                    "sichtbar (Docker-Dateifreigaben prüfen)"
                    + (f"; {result.error}" if result.error else "")
                ),
            )
            self._visibility[cwd] = result
        return result

    def _run(
        self, argv: list[str], stdin: str, timeout_s: float,
        cwd: Path, env: dict[str, str],
    ) -> TurnResult:
        name = f"ki-dev-{uuid4().hex[:12]}"
        command = self._command(argv, cwd, name, env)
        launcher_env = dict(env)
        if "KI_DEV_AGENT_IMAGE" not in launcher_env:
            launcher_env["KI_DEV_AGENT_IMAGE"] = (
                os.environ["KI_DEV_AGENT_IMAGE"]
                if "KI_DEV_AGENT_IMAGE" in os.environ else image_tag()
            )
        try:
            result = run_cli_turn(
                command, stdin=stdin, timeout_s=timeout_s,
                env=launcher_env,
            )
        except BaseException as exc:
            problem = self._stop(name, launcher_env)
            if problem:
                exc.add_note(problem)
            raise
        if result.status is TurnStatus.OK:
            return result
        problem = self._stop(name, launcher_env)
        if problem:
            return replace(result, error=f"{result.error}; {problem}")
        return result

    def call_file_parent(self, cwd: Path | None) -> Path:
        """Ordner für Dateien, die der Prozess im Container lesen soll.

        Das System-Temp des Hosts bindet der Launcher nicht ein. Das
        Git-Verzeichnis des Worktrees dagegen immer, unter demselben
        Pfad, und nichts darin erscheint im Diff.
        """
        if cwd is None:
            raise ValueError("Lauf im Container braucht ein workdir")
        output = run_command(
            [
                *HOST_GIT,
                "-C",
                str(cwd),
                "rev-parse",
                "--absolute-git-dir",
            ]
        )
        if output.exit_code != 0:
            raise ValueError(
                f"{cwd} ist kein Git-Worktree; der Container bindet "
                "nur Worktrees ein"
            )
        parent = Path(output.stdout.strip()) / CALL_FILES
        parent.mkdir(exist_ok=True)
        return parent

    def _command(
        self,
        argv: list[str],
        cwd: Path,
        name: str,
        env: dict[str, str],
    ) -> list[str]:
        forwarded = [
            argument
            for variable in sorted(env)
            if variable != "KI_DEV_AGENT_IMAGE"
            for argument in ("--env", variable)
        ]
        return [
            str(self.launcher),
            "--workdir",
            str(cwd),
            *(["--workdir-readonly"] if self.worktree_readonly else []),
            "--name",
            name,
            *[argument for path in self.references
              for argument in ("--mount-ro", str(path))],
            *(["--beads-source", str(self.beads_source)]
              if self.beads_source is not None else []),
            *forwarded,
            "run",
            *argv,
        ]

    def _stop(self, name: str, env: dict[str, str]) -> str | None:
        """Container entfernen; ein Fehlschlag wird gemeldet, denn ein
        verbliebener Container verbraucht weiter Kontingent."""
        result = run_cli_turn(
            [str(self.launcher), "stop", name],
            stdin="",
            timeout_s=STOP_TIMEOUT_S,
            env=env,
        )
        if result.status is TurnStatus.OK:
            return None
        return f"Container {name} nicht entfernt: {result.error}"
