"""Operation ``checks``: deterministischer Vorlauf eines Projekts.

Umsetzung der im Ablauf deklarierten Operation
(``implement.toml``, Zustand ``implement.preflight``); der
Aufrufer steckt sie beim Start in den Ausführer
(``MachineOperation``). Datenfluss: ``load_preflight_config`` und
``run_preflight`` (Schreibwirkung: Prozessaufrufe, Prüfartefakt)
liefern einen ``PreflightReport``;
``format_command_result`` und ``artifact_line`` formatieren ihn.
Die Übergabe rendert der Ausführer (``ki_dev.runner.turns``, Baustein
``report`` in ``ki_dev.ops.context.blocks``).
Unabhängig von Ausführer und Adapter: kein Checkpoint, kein Commit,
keine Runden-/Sicherheitsgrenzen, keine Agentensteuerung.
Prozessaufrufe laufen ohne Shell in der Projektwurzel; die Umgebung
wird nicht eingeschränkt (geerbte Umgebung des Aufrufers).

Der Vorlauf selbst ruft kein Git auf und braucht kein Repository.
"""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from plumbum import ProcessTimedOut, local
from plumbum.machines.local import LocalCommand

from ki_dev.process_text import bounded

from .preflight_config import (
    ARGV_SCHEMA as ARGV_SCHEMA,
)
from .preflight_config import (
    CONFIG_FILE as CONFIG_FILE,
)
from .preflight_config import (
    CONFIG_SOURCE as CONFIG_SOURCE,
)
from .preflight_config import (
    CONFIG_TABLE as CONFIG_TABLE,
)
from .preflight_config import (
    CommandResult as CommandResult,
)
from .preflight_config import CommandRunner
from .preflight_config import (
    CommandSpec as CommandSpec,
)
from .preflight_config import (
    PreflightConfig as PreflightConfig,
)
from .preflight_config import (
    PreflightConfigError as PreflightConfigError,
)
from .preflight_config import (
    PreflightExecutionError as PreflightExecutionError,
)
from .preflight_config import (
    PreflightReport as PreflightReport,
)
from .preflight_config import (
    argv_character_problem as argv_character_problem,
)
from .preflight_config import (
    is_partial as is_partial,
)
from .preflight_config import (
    load_preflight_config as load_preflight_config,
)
from .preflight_config import (
    read_toml as read_toml,
)
from .preflight_config import (
    report_data as report_data,
)
from .preflight_config import (
    report_of as report_of,
)
from .preflight_output import (
    _MAX_FAILURE_DETAIL_CHARS,
    _exit_detail,
)
from .preflight_output import (
    ADDED_MARKER as ADDED_MARKER,
)
from .preflight_output import (
    artifact_line as artifact_line,
)
from .preflight_output import (
    format_command_result as format_command_result,
)
from .preflight_output import (
    report_name as report_name,
)
from .preflight_parallel import run_specs, serialized

ARTIFACT_DIR = Path(".local/handoff/preflight")
_PATH_SEPARATORS = tuple(sep for sep in (os.sep, os.altsep) if sep)


def run_preflight(
    config: PreflightConfig,
    project_root: Path,
    on_start: Callable[[str], None] | None = None,
    *,
    parallel: int,
    command_runner: CommandRunner | None = None,
    all_stages: bool = False,
) -> PreflightReport:
    """Korrekturen seriell, dann Prüfungen, ohne Shell/Commit/Reset.

    Ohne ``all_stages`` werden Prüfungen der Stufe ``final``
    zurückgestellt (Status ``deferred``); der Schlussvorlauf setzt es.
    Höchstens ``parallel`` Prüfungen laufen gleichzeitig
    (``preflight_parallel``); Ergebnisse in Konfigurationsreihenfolge.

    ``on_start`` erhält beim Start jedes Befehls eine bereinigte
    Fortschrittszeile (``progress_line``), serialisiert; ausgelassene
    Befehle melden keinen Start. Die Ausgabe bleibt beim Aufrufer.

    Bricht bei der ersten fehlgeschlagenen Korrektur ab; bereits
    erfolgte Änderungen bleiben stehen (kein automatischer Rückbau).
    Restliche Korrekturen gelten dann als ausgelassen, Prüfungen
    laufen in diesem Fall nicht. Den Stand nach dem Vorlauf hält der
    Planungsablauf fest; Änderungen danach führen vor einem PASS zu
    einem neuen Vorlauf.
    """
    started_at = _utc_now().strftime("%Y-%m-%dT%H:%M:%SZ")
    results: list[CommandResult] = []
    corrections_ok = True
    for spec in config.corrections:
        if not corrections_ok:
            results.append(_omitted(
                spec, "ausgelassen: vorherige Korrektur fehlgeschlagen"
            ))
            continue
        result = _run_started(
            project_root, spec, on_start, command_runner
        )
        results.append(result)
        if result.status != "pass":
            corrections_ok = False

    if not corrections_ok:
        results.extend(_omitted(
            spec, "ausgelassen: Korrektur fehlgeschlagen, Prüfung "
            "nicht gestartet",
        ) for spec in config.checks)
        return _finish(project_root, results, started_at, valid=False)

    held = [_held(spec, all_stages) for spec in config.checks]
    pending = [
        spec
        for spec, result in zip(config.checks, held, strict=True)
        if result is None
    ]
    report_start = serialized(on_start)
    ran = run_specs(
        pending,
        lambda spec: _run_started(
            project_root, spec, report_start, command_runner
        ),
        parallel,
    )
    started = iter(ran)
    results.extend(next(started) if h is None else h for h in held)
    valid = all(result.status == "pass" for result in ran)
    return _finish(project_root, results, started_at, valid=valid)


def _held(spec: CommandSpec, all_stages: bool) -> CommandResult | None:
    """Ergebnis einer Prüfung, die nicht startet; ``None`` startet.
    Ausgelassen geht vor zurückgestellt: ein Teillauf bleibt ohne
    PASS, auch bei einer Prüfung der Stufe final."""
    if spec.skip_reason is not None:
        return _skipped(spec)
    if spec.stage == "final" and not all_stages:
        return _deferred(spec)
    return None


def _omitted(spec: CommandSpec, detail: str) -> CommandResult:
    """Befehl, der nach fehlgeschlagener Korrektur nicht startet."""
    return CommandResult(
        spec.name, spec.argv, "omitted", None, detail,
        omitted=True, added=spec.added,
    )


def _skipped(spec: CommandSpec) -> CommandResult:
    """Per --preflight-skip ausgelassene Prüfung; startet nicht."""
    return CommandResult(
        spec.name, spec.argv, "skipped", None,
        f"ausgelassen per --preflight-skip: {spec.skip_reason}",
        omitted=True, added=spec.added, skip_reason=spec.skip_reason,
    )


def _deferred(spec: CommandSpec) -> CommandResult:
    """Prüfung der Stufe final; läuft erst im Schlussvorlauf."""
    return CommandResult(
        spec.name, spec.argv, "deferred", None,
        "zurückgestellt bis zum Schlussvorlauf (stage = final)",
        omitted=True, added=spec.added,
    )


def progress_line(spec: CommandSpec) -> str:
    """Fortschrittszeile für einen gestarteten Befehl."""
    return (
        f"Vorlauf: {report_name(spec.name)} läuft "
        f"(Timeout {spec.timeout_s:g} s) …"
    )


def _run_started(
    project_root: Path,
    spec: CommandSpec,
    on_start: Callable[[str], None] | None,
    command_runner: CommandRunner | None,
) -> CommandResult:
    if on_start is not None:
        on_start(progress_line(spec))
    return (command_runner or _run_command)(project_root, spec)


def _with_partial_results(results: list[CommandResult], func, *args):
    """Ruft ``func`` auf; hängt bereits gelaufene Befehle an einen
    ``PreflightExecutionError`` an, statt sie mit ihm zu verwerfen."""
    try:
        return func(*args)
    except PreflightExecutionError as exc:
        raise PreflightExecutionError(
            str(exc), partial_results=tuple(results)
        ) from exc


def _finish(
    project_root: Path,
    results: list[CommandResult],
    started_at: str,
    *,
    valid: bool,
) -> PreflightReport:
    commands = tuple(results)
    artifact = _with_partial_results(
        results,
        _write_artifact,
        project_root,
        started_at,
        commands,
        valid,
    )
    return PreflightReport(started_at, commands, valid, artifact)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _run_command(
    project_root: Path, spec: CommandSpec
) -> CommandResult:
    """Einen Befehl ohne Shell in der Projektwurzel ausführen.

    Startfehler, Timeout und fehlerhafter Exitstatus bleiben
    unterscheidbar; die Prozessausgabe geht nur bereinigt und begrenzt
    in die Diagnose. Plumbum dekodiert sie als UTF-8 und verwirft
    ungültige Bytes, statt sie zu ersetzen -- für eine bereits
    gekürzte Diagnose ist das gleichwertig.

    ``env`` wird ausdrücklich übergeben, weil Plumbum sonst nur seine
    beim Import erstellte Kopie von ``os.environ`` weiterreicht; der
    Vorlauf schränkt die Umgebung aber nicht ein. Plumbum legt die
    übergebene Umgebung über die Kopie, sodass eine nach dem Import
    gelöschte Variable sichtbar bliebe. Für den einmaligen CLI-Aufruf,
    den der Vorlauf bedient, fallen Import- und Startzeitpunkt
    zusammen; dafür wird keine weitere Umgebungsverwaltung gebaut. Die
    Programmsuche in ``_program`` liest ``os.environ`` ohnehin direkt.
    """
    program = _program(project_root, spec.argv[0])
    if program is None:
        return _start_failure(
            spec, f"{spec.argv[0]} nicht im PATH gefunden"
        )
    try:
        exit_code, stdout, stderr = program.run(
            spec.argv[1:],
            retcode=None,
            timeout=spec.timeout_s,
            cwd=project_root,
            env=os.environ,
        )
    except ProcessTimedOut:
        return CommandResult(
            spec.name,
            spec.argv,
            "fail",
            None,
            f"Timeout nach {spec.timeout_s:g} s",
            omitted=False,
            added=spec.added,
        )
    except OSError as exc:
        return _start_failure(spec, str(exc))
    return CommandResult(
        spec.name,
        spec.argv,
        "pass" if exit_code == 0 else "fail",
        exit_code,
        _exit_detail(exit_code, stdout + stderr),
        omitted=False,
        added=spec.added,
    )


def _program(project_root: Path, program: str) -> LocalCommand | None:
    """argv[0] wie ``execvp`` auflösen; ``None`` heißt nicht gefunden.

    Enthält der Name einen Pfadtrenner, gilt er relativ zum
    Arbeitsverzeichnis des Befehls -- Plumbum löst relative
    Programmpfade sonst gegen das Arbeitsverzeichnis des Aufrufers
    auf, und ``scripts/pruefe.sh`` (die vom Vorlaufvertrag für längere
    Logik vorgesehene Form) wäre je nach Startort ein Startfehler.

    Ein Name ohne Trenner wird im aktuellen ``PATH`` gesucht, exakt
    und selbst: ``local[name]`` würde zu ``pruef_werkzeug``
    ersatzweise auch ``pruef-werkzeug`` und ``pruef.werkzeug``
    starten, also einen anderen als den konfigurierten Befehl.
    """
    if any(sep in program for sep in _PATH_SEPARATORS):
        return local[str(project_root / program)]
    resolved = shutil.which(program, path=os.environ.get("PATH"))
    return None if resolved is None else local[resolved]


def _start_failure(spec: CommandSpec, reason: str) -> CommandResult:
    return CommandResult(
        spec.name,
        spec.argv,
        "fail",
        None,
        bounded(f"Startfehler: {reason}", _MAX_FAILURE_DETAIL_CHARS),
        omitted=False,
        added=spec.added,
    )


def _write_artifact(
    project_root: Path,
    started_at: str,
    commands: tuple[CommandResult, ...],
    valid: bool,
) -> Path:
    """Bericht mit vollständiger argv ablegen; Pfad relativ zur
    Projektwurzel zurückgeben (so erscheint er in der Ausgabe)."""
    directory = project_root / ARTIFACT_DIR
    payload = {
        "started_at": started_at,
        "valid": valid,
        "partial": is_partial(commands),
        "commands": [
            {
                "name": report_name(item.name),
                "argv": list(item.argv),
                "status": item.status,
                "exit_code": item.exit_code,
                "detail": item.bounded_detail,
                "omitted": item.omitted,
                "added_args": list(item.added),
                "skip_reason": item.skip_reason,
            }
            for item in commands
        ],
    }
    try:
        directory.mkdir(parents=True, exist_ok=True)
        try:
            with (directory / ".gitignore").open(
                "x", encoding="utf-8"
            ) as ignore:
                ignore.write("*\n")
        except FileExistsError:
            pass
        # Mikrosekunden, damit zwei Vorläufe in derselben Sekunde nicht
        # dasselbe Artefakt überschreiben.
        stamp = _utc_now().strftime("%Y%m%dT%H%M%S.%fZ")
        name = f"{stamp}.json"
        (directory / name).write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
        )
    except OSError as exc:
        raise PreflightExecutionError(
            f"Prüfartefakt nicht schreibbar: {exc}"
        ) from exc
    return ARTIFACT_DIR / name
