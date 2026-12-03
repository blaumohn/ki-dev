"""Prüfbefehl aus dem Profil mit optionalem Skript auf stdin."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Protocol

from plumbum import ProcessTimedOut

from ki_dev.deltas import HOST_GIT
from ki_dev.flow.binding import OperationSpec
from ki_dev.process_text import clean

from .preflight import _program

RECHECK = "checks.recheck"
_MAX_LINES = 20
_GIT_TIMEOUT_S = 10.0


def recheck_spec(check: Recheck | None) -> OperationSpec:
    return OperationSpec(
        partial(_execute, check),
        {"type": "array", "maxItems": 0},
        {
            "type": "object",
            "required": ["event", "wrong"],
            "properties": {
                "event": {"enum": ["ok", "wrong"]},
                "wrong": {
                    "type": "array",
                    "items": {"type": "string"},
                    "maxItems": _MAX_LINES,
                },
            },
            "additionalProperties": False,
        },
    )


class _ProcessResult(Protocol):
    @property
    def status(self) -> str: ...

    @property
    def exit_code(self) -> int | None: ...

    @property
    def stdout(self) -> str: ...


class _ContainerRunner(Protocol):
    @property
    def references(self) -> tuple[Path, ...]: ...

    def __call__(
        self, argv: list[str], *,
        stdin: str, cwd: Path, timeout_s: float,
    ) -> _ProcessResult: ...


@dataclass(frozen=True)
class Recheck:
    workdir: Path
    argv: tuple[str, ...]
    timeout_s: float
    stdin_file: Path | None
    process: _ContainerRunner | None

    @classmethod
    def from_profile(
        cls,
        values: Mapping | None,
        workdir: Path,
        process: _ContainerRunner | None,
    ) -> Recheck | None:
        if values is None:
            return None
        stdin_file = values.get("stdin_file")
        return cls(
            workdir.resolve(),
            tuple(values["argv"]),
            values["timeout_s"],
            Path(stdin_file) if stdin_file is not None else None,
            process,
        )


class _StdinFileError(ValueError):
    """Die für stdin konfigurierte Datei kann nicht verwendet werden."""


def stdin_problem(check: Recheck) -> str | None:
    """Verletzte Regel für ``stdin_file`` mit der Meldung der Prüfung,
    sonst ``None``; liest nur."""
    try:
        _read_stdin(check)
    except _StdinFileError as exc:
        return str(exc)
    return None


def _execute(check: Recheck | None) -> dict[str, object]:
    if check is None:
        return _wrong("Profiltabelle [recheck] fehlt")
    try:
        stdin = _read_stdin(check)
    except _StdinFileError as exc:
        return _wrong(str(exc))
    if check.process is None:
        return _run_local(check, stdin)
    return _run_container(check, stdin, check.process)


def _read_stdin(check: Recheck) -> str:
    path = check.stdin_file
    if path is None:
        return ""
    if path.is_absolute():
        raise _StdinFileError(
            f"stdin_file muss relativ sein: {str(path)!r}"
        )
    candidate = check.workdir / path
    lexical = Path(os.path.abspath(candidate))
    try:
        resolved = candidate.resolve()
    except (OSError, RuntimeError, ValueError):
        raise _StdinFileError(
            f"stdin_file nicht lesbar: {str(path)!r}"
        ) from None
    unreadable = f"stdin_file nicht lesbar: {str(resolved)!r}"
    try:
        _require_outside(check, lexical, resolved)
        if not resolved.is_file():
            raise _StdinFileError(unreadable)
        return resolved.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        raise _StdinFileError(
            f"{unreadable} (kein gültiges UTF-8)"
        ) from None
    except OSError:
        raise _StdinFileError(unreadable) from None


def _require_outside(
    check: Recheck, lexical: Path, resolved: Path,
) -> None:
    # Bei Symlinks zählen der sichtbare Pfad und das aufgelöste Ziel.
    parents = _parent_identities(lexical, resolved)
    if _directory_identity(check.workdir) in parents:
        raise _StdinFileError(
            "stdin_file muss außerhalb des Arbeitsordners liegen: "
            f"{str(resolved)!r}"
        )
    if check.process is None:
        return
    for reference in check.process.references:
        if _directory_identity(reference) in parents:
            raise _StdinFileError(
                "stdin_file muss außerhalb von [container].references "
                f"liegen: {str(resolved)!r}"
            )
    _require_outside_git_mount(check.workdir, parents, resolved)


def _parent_identities(*paths: Path) -> set[tuple[int, int]]:
    parents = {parent for path in paths for parent in path.parents}
    identities = set()
    for parent in parents:
        try:
            identities.add(_directory_identity(parent))
        except (FileNotFoundError, NotADirectoryError):
            continue
    return identities


def _directory_identity(path: Path) -> tuple[int, int]:
    info = path.stat()
    return info.st_dev, info.st_ino


def _require_outside_git_mount(
    workdir: Path, parents: set[tuple[int, int]], resolved: Path,
) -> None:
    prefix = f"stdin_file {str(resolved)!r}:"
    failure = f"{prefix} Git-Mount nicht ermittelbar"
    try:
        git_dir = _directory_identity(_git_common_dir(workdir))
    except _StdinFileError as exc:
        raise _StdinFileError(f"{failure} ({exc})") from exc
    except (OSError, ValueError) as exc:
        raise _StdinFileError(failure) from exc
    if git_dir in parents:
        raise _StdinFileError(
            f"{prefix} muss außerhalb des gemeinsamen "
            "Git-Verzeichnisses liegen"
        )


def _git_common_dir(workdir: Path) -> Path:
    # Dieselbe Abfrage wie im Launcher (agent-container-workdir.sh).
    program = _program(workdir, HOST_GIT[0])
    if program is None:
        raise _StdinFileError("Git fehlt")
    try:
        code, stdout, _ = program.run(
            [*HOST_GIT[1:], "rev-parse", "--path-format=absolute",
             "--git-common-dir"],
            cwd=workdir, env=os.environ, retcode=None,
            timeout=_GIT_TIMEOUT_S,
        )
    except ProcessTimedOut as exc:
        raise _StdinFileError(
            "Git-Abfrage überschritt die Zeitgrenze"
        ) from exc
    except OSError as exc:
        raise _StdinFileError("Git-Start fehlgeschlagen") from exc
    git_dir = Path(stdout.removesuffix("\n"))
    if code != 0 or not git_dir.is_absolute():
        raise _StdinFileError(
            f"Git-Abfrage lieferte kein Verzeichnis, Exitstatus {code}"
        )
    return git_dir


def _run_local(check: Recheck, stdin: str) -> dict[str, object]:
    program = _program(check.workdir, check.argv[0])
    if program is None:
        return _wrong("Prozessstart fehlgeschlagen: Programm fehlt")
    try:
        exit_code, stdout, _ = (program << stdin).run(
            check.argv[1:], retcode=None, timeout=check.timeout_s,
            cwd=check.workdir, env=os.environ,
        )
    except ProcessTimedOut:
        return _timeout(check)
    except OSError:
        return _wrong("Prozessstart fehlgeschlagen")
    return _finished(exit_code, stdout)


def _run_container(
    check: Recheck, stdin: str, process: _ContainerRunner,
) -> dict[str, object]:
    result = process(
        list(check.argv), stdin=stdin, cwd=check.workdir,
        timeout_s=check.timeout_s,
    )
    if result.status == "timeout":
        return _timeout(check)
    if result.status == "start_error" or result.exit_code is None:
        return _wrong("Prozessstart im Container fehlgeschlagen")
    return _finished(result.exit_code, result.stdout)


def _finished(exit_code: int, stdout: str) -> dict[str, object]:
    if exit_code == 0:
        return {"event": "ok", "wrong": []}
    lines = stdout.splitlines()[:_MAX_LINES]
    return {
        "event": "wrong",
        "wrong": [clean(line) for line in lines],
    }


def _timeout(check: Recheck) -> dict[str, object]:
    return _wrong(f"Zeitgrenze von {check.timeout_s:g} s überschritten")


def _wrong(reason: str) -> dict[str, object]:
    return {"event": "wrong", "wrong": [reason]}
