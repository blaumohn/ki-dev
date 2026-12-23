"""Prozesslauf im Agent-Container: ``agent-container run CLI ARGS``.

Liegt unter dem Executor: Adapter und Prüfbefehle bauen ihren Aufruf
wie sonst, nur der Prozessstart setzt den Launcher davor. Der Launcher
bindet den Worktree ``cwd`` und sein eigenes Paket ki_dev ein; vor dem
ersten Aufruf je ``cwd`` prüft der Prozess, ob der Container den Ordner
sieht und dieselbe Fassung von ki_dev importiert.
"""

from __future__ import annotations

import json
import sys
import time
from dataclasses import dataclass, field, replace
from functools import cache
from pathlib import Path
from typing import ClassVar
from uuid import uuid4

from jsonschema import Draft202012Validator

from ki_dev.deltas import HOST_GIT, run_command
from ki_dev.package_digest import PACKAGE_DIR, package_digest
from ki_dev.runtime_version import read_runtime
from ki_dev.xdg_paths import data_home

from .contract import TurnResult, TurnStatus
from .process import DEFAULT_TIMEOUT_S, run_cli_turn

STOP_TIMEOUT_S = 30.0
# Unterordner des Git-Verzeichnisses (oder von ``empty_workdir``) für
# Dateien eines Aufrufs.
CALL_FILES = "ki-dev-calls"
# Setzt der Prozess für den Launcher selbst; nicht in den Container.
LAUNCHER_VARIABLES = ("KI_DEV_AGENT_IMAGE", "KI_DEV_AGENT_PACKAGE")
# Meldet Pfad und Prüfsumme des ki_dev, das der Container importiert.
PACKAGE_PROBE = ("python", "-m", "ki_dev.package_digest")
_PACKAGE_REPORT = Draft202012Validator({
    "type": "object",
    "required": ["path", "sha256"],
    "additionalProperties": False,
    "properties": {
        "path": {"type": "string", "minLength": 1},
        "sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
    },
})


def default_launcher() -> Path:
    """Launcher der eigenen Runtime-Version aus ``make setup-runtime``.

    Ohne Marker neben dem venv (``.venv`` aus ``make setup``) gilt die
    aktive Version: ``current`` wird hier einmal auf den Versionsordner
    aufgelöst, damit ein späteres Umschalten den Launcher des Prozesses
    nicht austauscht. Fehlt ``current``, bleibt der Pfad unaufgelöst und
    der Aufrufer meldet den fehlenden Launcher.
    """
    runtime = read_runtime(Path(sys.prefix).resolve())
    if runtime is not None:
        return runtime.launcher
    current = data_home() / "ki-dev/current"
    if current.exists():
        current = current.resolve()
    return current / "agent-container/scripts/agent-container"


@dataclass(frozen=True)
class ContainerProcess:
    """Gleiche Signatur wie :func:`run_cli_turn`, Lauf im Container.

    ``env`` enthält nur die Werte des Aufrufs: Die Host-Umgebung gehört
    nicht in den Container. ``image`` wählt das Image des Launchers für
    jeden Aufruf; der Prozess liest dafür keine Umgebung. Der Name je
    Aufruf erlaubt das Entfernen, wenn der Docker-Client stirbt, der
    Container aber weiterliefe. ``mounts`` nennt Mount-Dateien des
    Launchers (``--mount NAME``); ihre Pfade kennt ki-dev nicht.
    ``empty_workdir`` ersetzt ``cwd`` durch einen leeren Ordner, und
    der Launcher bindet dann nichts weiter aus dem Lauf ein.
    """

    version_probe_timeout_s: ClassVar[float] = 60.0

    launcher: Path
    image: str
    references: tuple[Path, ...] = ()
    mounts: tuple[str, ...] = ()
    beads_source: Path | None = None
    worktree_readonly: bool = False
    empty_workdir: Path | None = None
    _visibility: dict[Path, TurnResult | None] = field(
        default_factory=dict, init=False, compare=False, repr=False
    )
    _package: dict[Path, TurnResult | None] = field(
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
        cwd = (self.empty_workdir or cwd).resolve()
        start = time.monotonic()
        problem = self._check_start(cwd, timeout_s, start, env or {})
        if problem is not None:
            return problem
        remaining = timeout_s - (time.monotonic() - start)
        if remaining <= 0:
            return _deadline_spent(timeout_s)
        return self._run(argv, stdin, remaining, cwd, env or {})

    def _check_start(
        self, cwd: Path, timeout_s: float, start: float,
        env: dict[str, str],
    ) -> TurnResult | None:
        """Sichtbarkeit, dann Fassung von ki_dev; beide teilen die
        Zeitgrenze des Aufrufs. Eindeutige Ergebnisse gelten je
        ``cwd``."""
        if cwd not in self._visibility:
            problem = self._check_workdir(cwd, timeout_s, env)
            if problem is not None:
                return problem
        if self._visibility[cwd] is not None:
            return self._visibility[cwd]
        if cwd not in self._package:
            remaining = timeout_s - (time.monotonic() - start)
            if remaining <= 0:
                return _deadline_spent(timeout_s)
            problem = self._check_package(cwd, remaining, env)
            if problem is not None:
                return problem
        return self._package[cwd]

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

    def _check_package(
        self, cwd: Path, timeout_s: float, env: dict[str, str]
    ) -> TurnResult | None:
        """Nimmt das ki_dev im Container an, wenn es dieselbe Prüfsumme
        hat wie das des Prozesses.

        Ein Arbeitsordner mit eigenem ``src/ki_dev`` (ki-dev selbst)
        gilt ohne Aufruf: Dort zählt sein Stand, und ein älterer kennt
        das Prüfmodul nicht.
        """
        if (cwd / "src/ki_dev").is_dir():
            self._package[cwd] = None
            return None
        result = self._run(
            list(PACKAGE_PROBE), "", timeout_s, cwd, env
        )
        if result.status in (
            TurnStatus.TIMEOUT, TurnStatus.START_ERROR
        ):
            return result
        report = _package_report(result)
        if report is not None and report["sha256"] == _own_digest():
            self._package[cwd] = None
            return None
        detail = (
            f"Paket im Container: {report['path']}"
            if report is not None
            else "Prüfmodul ki_dev.package_digest fehlt oder liefert "
            f"keine gültige Ausgabe (Exitcode {result.exit_code})"
        )
        problem = replace(
            result, status=TurnStatus.START_ERROR,
            error=(
                "ki-dev im Container weicht von der Fassung des Laufs "
                f"ab; {detail}"
            ),
        )
        self._package[cwd] = problem
        return problem

    def _run(
        self, argv: list[str], stdin: str, timeout_s: float,
        cwd: Path, env: dict[str, str],
    ) -> TurnResult:
        name = f"ki-dev-{uuid4().hex[:12]}"
        command = self._command(argv, cwd, name, env)
        launcher_env = {
            **env, "KI_DEV_AGENT_IMAGE": self.image,
            "KI_DEV_AGENT_PACKAGE": str(PACKAGE_DIR),
        }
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
        Pfad, und nichts darin erscheint im Diff; mit ``empty_workdir``
        gilt dessen Unterordner.
        """
        if cwd is None:
            raise ValueError("Lauf im Container braucht ein workdir")
        if self.empty_workdir is not None:
            parent = self.empty_workdir / CALL_FILES
            parent.mkdir(exist_ok=True)
            return parent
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
            if variable not in LAUNCHER_VARIABLES
            for argument in ("--env", variable)
        ]
        if self.empty_workdir is not None:
            return [
                str(self.launcher), "--empty-workdir", str(cwd),
                "--name", name, *forwarded, "run", *argv,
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
            *[argument for mount in self.mounts
              for argument in ("--mount", mount)],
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


def _deadline_spent(timeout_s: float) -> TurnResult:
    return TurnResult(
        TurnStatus.TIMEOUT, None, "", "", (), timeout_s,
        "Startprüfungen haben die Zeitgrenze verbraucht",
    )


def _package_report(result: TurnResult) -> dict[str, str] | None:
    """Ausgabe der Paketprüfung; ``None`` bei Fehlschlag oder ungültiger
    Ausgabe, die beide als Abweichung gelten."""
    if result.status is not TurnStatus.OK:
        return None
    try:
        report = json.loads(result.stdout)
    except ValueError:
        return None
    if not _PACKAGE_REPORT.is_valid(report):
        return None
    return report


@cache
def _own_digest() -> str:
    """Prüfsumme des ki_dev, das dieser Prozess geladen hat."""
    return package_digest(PACKAGE_DIR)
