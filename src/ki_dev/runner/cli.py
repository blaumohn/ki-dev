"""Zusammenstellung der Paket-Befehle über den einen Ausführer.

Dieser CLI-Einstieg steckt Paket-Ops, Katalog und Executoren ein;
der Ausführer selbst bleibt unabhängig von dieser Zusammenstellung.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from contextlib import chdir
from dataclasses import asdict, replace
from functools import partial
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.text import Text

from ki_dev.adapter import manual
from ki_dev.adapter.executors import Access, TurnStatus
from ki_dev.adapter.registry import executor_specs
from ki_dev.deltas import (
    DeltaCommandError,
    capture_git_ref,
    capture_media_refs,
)
from ki_dev.deltas.beads_changes import beads_store_exists
from ki_dev.flow.binding import BindingError
from ki_dev.flow.model import Flow, FlowError
from ki_dev.flow_ops.review import package_ops as package_ops
from ki_dev.handoff_limit_config import load_base_max_chars
from ki_dev.ops.checks import PREFLIGHT
from ki_dev.ops.checks.options import (
    PreflightOptionError,
    apply_preflight_options,
)
from ki_dev.ops.checks.preflight import (
    CommandSpec,
    PreflightConfig,
    PreflightConfigError,
    load_preflight_config,
)
from ki_dev.ops.checks.preflight_config import (
    CONFIG_FILE,
    CONFIG_TABLE,
    CommandResult,
    read_toml,
)
from ki_dev.ops.checks.preflight_output import _exit_detail
from ki_dev.ops.checks.recheck import Recheck
from ki_dev.ops.context.bead_input import BeadInputInvalidError
from ki_dev.ops.context.beads_reader import BeadsReadError, read_issue
from ki_dev.ops.context.beads_scope import read_set
from ki_dev.ops.context.blocks import next_step_lines
from ki_dev.ops.git.finalizer import RepositoryFinalizer
from ki_dev.ops.git.identity import git_identity
from ki_dev.ops.git.support import FinalizationFailure
from ki_dev.run_paths import default_runs_dir
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner.adapter_option import (
    ADAPTER,
    apply,
    resolve,
)
from ki_dev.runner.beads import BeadsMount
from ki_dev.runner.container import container_process
from ki_dev.runner.dispatch import Dispatch, role_of
from ki_dev.runner.history import run_history, status_document
from ki_dev.runner.meter import Meter
from ki_dev.runner.package import PackageRunner
from ki_dev.runner.profile import (
    DEFAULT_CHECK_TIMEOUT_S,
    Profile,
    ProfileError,
    executors,
    limits,
    load_profile,
)
from ki_dev.runner.resume import (
    SourceHaltError,
    profile_path,
    resume_run,
    snapshot,
)
from ki_dev.runner.safety import CallLedger
from ki_dev.runner.turns import recorded_turn_path
from ki_dev.step.boundary import guideline_choice
from ki_dev.step.options import (
    PreflightRequest,
    PreflightValues,
    preflight_request,
)
from ki_dev.step.package import Call, load_package_ops
from ki_dev.step.projection import Package
from ki_dev.step.rendering import Rendering

RUNS = Annotated[Path | None, typer.Option("--runs-dir")]
_ERRORS = (ValueError, OSError, BeadsReadError, BeadInputInvalidError,
           FlowError, RunStoreError, BindingError, FinalizationFailure,
           DeltaCommandError)


def commands(flow: Flow, path: Path) -> typer.Typer:
    """Start, Status und Verlauf für einen Ablauf mit Profil."""
    app = typer.Typer(
        help=f"Ablauf {flow.name} ({path}) mit Profil fahren.",
        no_args_is_help=True, add_completion=False,
    )

    @app.command()
    def start(
        bead_id: Annotated[str, typer.Argument(metavar="BEAD")],
        profile: Annotated[str, typer.Option("--profile")] = "default",
        run_id: Annotated[
            str | None, typer.Option("--run-id")
        ] = None,
        adapter: ADAPTER = None,
        runs_dir: RUNS = None,
    ) -> None:
        """Neuen Lauf für BEAD starten."""
        _execute(lambda: start_run(
            flow, bead_id, profile, run_id,
            runs_dir or default_runs_dir(), adapter=adapter,
        ))

    @app.command()
    def resume(
        run_id: str,
        profile: Annotated[
            str | None, typer.Option("--profile")
        ] = None,
        answer: Annotated[
            str | None, typer.Option("--answer")
        ] = None,
        accept_beads: Annotated[
            str | None, typer.Option("--accept-beads")
        ] = None,
        reconcile_result: Annotated[
            Path | None, typer.Option("--reconcile-result")
        ] = None,
        preflight_args: Annotated[
            list[str] | None, typer.Option(
                "--preflight-args", metavar="NAME=ARGS",
                help="Prüfargumente anhängen (wiederholbar; Teillauf).",
            ),
        ] = None,
        preflight_skip: Annotated[
            list[str] | None, typer.Option(
                "--preflight-skip", metavar="NAME=GRUND",
                help="Prüfung auslassen (wiederholbar; Teillauf).",
            ),
        ] = None,
        adapter: ADAPTER = None,
        runs_dir: RUNS = None,
    ) -> None:
        """Angehaltenen Lauf mit seinen wirksamen Grenzen fortsetzen."""
        def continue_run():
            preflight = preflight_request(
                PreflightValues(
                    preflight_args or [], preflight_skip or [],
                ),
                any(b.do == PREFLIGHT for b in flow.bindings.values()),
            )
            if adapter and reconcile_result is not None:
                raise ValueError("Abgleich nicht mit --adapter mischen")
            return resume_run(
                flow, RunStore(
                    (runs_dir or default_runs_dir()).resolve(), run_id
                ), profile, answer, accept_beads, reconcile_result,
                build=partial(_runner, vet=False), adapter=adapter,
                read_issue=read_issue,
                next_step_lines=next_step_lines,
                extra=preflight.extra, skip=preflight.skip,
            )

        _execute(continue_run)

    @app.command()
    def status(run_id: str, runs_dir: RUNS = None) -> None:
        """Status und Verbrauch lesen, ohne Executor-Aufruf."""
        _execute(lambda: status_document(
            RunStore(runs_dir or default_runs_dir(), run_id)
        ))

    @app.command()
    def history(run_id: str, runs_dir: RUNS = None) -> None:
        """Runden, Tests, Review und Abschluss des Laufs zeigen."""
        try:
            lines = run_history(
                RunStore(runs_dir or default_runs_dir(), run_id)
            )
        except _ERRORS as exc:
            _abort(str(exc))
        for line in lines:
            print(line)

    return app


def start_run(
    flow: Flow, bead_id: str, profile_name: str,
    run_id: str | None, runs_dir: Path,
    *, adapter: list[str] | None = None,
) -> dict:
    """Profil prüfen und den Paket-Ausführer vollständig verbinden."""
    profile = load_profile(profile_path(profile_name))
    overrides = resolve(adapter or [], profile.roles)
    container_process(profile.container)
    roles = {
        operation.role
        for state in flow.states.values()
        for operation in state.operations
        if operation.do not in flow.bindings
        and operation.role is not None
    }
    for role in sorted(roles - profile.roles.keys()):
        raise ProfileError(f"{role}: required")
    store = RunStore(runs_dir.resolve(), run_id or uuid.uuid4().hex)
    saved_profile = snapshot(profile)
    with chdir(profile.workdir.resolve()):
        issue = read_issue(bead_id, Path.cwd())
        runner = _runner(flow, apply(profile, overrides), store, issue)
        data = {
            "profile": saved_profile,
            "adapter_overrides": overrides,
            "bead_id": issue.id or bead_id,
            "run_base": (
                asdict(capture_media_refs(Path.cwd()))
                if beads_store_exists(Path.cwd())
                else capture_git_ref(Path.cwd()).value
            ),
            "task": {
                "run_id": store.run_id, "workdir": str(Path.cwd()),
                "access_profile": profile.access_profile,
                "beads_read_set": read_set(issue),
            },
        }
        if profile.usage_task is not None:
            data["usage_task"] = profile.usage_task
        runner.start(
            data, limits=limits(profile), manifest_extra={
                "profile": {
                    "path": str(profile.path),
                    "sha256": profile.sha256,
                },
            },
        )
    return status_document(store)


def _runner(
    flow: Flow, profile: Profile, store: RunStore, issue,
    *, extra: Mapping[str, tuple[str, ...]] | None = None,
    skip: Mapping[str, str] | None = None, vet: bool = True,
) -> PackageRunner:
    """Gemeinsame Zusammenstellung für Start und Fortsetzung; die
    Fortsetzung übergibt ``vet=False``: nur der Start prüft die
    Befehle der Kriterien."""
    preflight = PreflightRequest(dict(extra or {}), dict(skip or {}))
    process = container_process(profile.container)
    ops = load_package_ops(flow)
    call = Call(
        issue, preflight=preflight,
        command_runner=(partial(_check, process) if process else None),
        recheck=Recheck.from_profile(
            profile.recheck, Path.cwd(), process),
        checks=tuple(
            CommandSpec(item["name"], tuple(item["argv"]),
                        item.get("timeout_s", DEFAULT_CHECK_TIMEOUT_S))
            for item in profile.tests
        ) if profile.tests else None,
    )
    if preflight.extra or preflight.skip:
        config = (
            PreflightConfig((), call.checks)
            if call.checks is not None
            else load_preflight_config(Path.cwd())
        )
        apply_preflight_options(config, preflight.extra, preflight.skip)
    call = replace(call, finalizer=_finalizer(profile.finalization))
    package = Package.create(flow, ops, call)
    rendering = Rendering(
        issue, flow, ops, guideline_choice(flow),
        load_base_max_chars(Path.cwd()),
        checks=_criteria_checks(flow, call) if vet else None,
    )
    agents = executors(profile, store, process=None)
    agents[None] = manual.ManualRelay(
        manual.Inbox(store.run_dir / "inbox"),
        "human", executor_specs()["inbox"],
    )
    beads = BeadsMount(Path.cwd(), store.run_dir)
    dispatch = Dispatch(
        flow, agents,
        render=lambda h: rendering.text(
            h.state, h.data,
            h.path or recorded_turn_path(flow, store.load_events()),
            h.attempt,
            answered_handoff=isinstance(
                agents.get(role_of(flow, h.state)), manual.ManualRelay
            ),
        )
        or "",
        read=lambda h, raw: ops.read(call, h, raw),
        workdir=Path.cwd(), store=store, meter=Meter(store, agents),
        ledger=CallLedger(store),
        output_schemas=ops.output_schemas,
        access=Access(profile.access_profile),
        process=process, beads=beads,
    )
    return PackageRunner(
        flow, package.bound, store, model=ops.model,
        turns=dispatch, resources=beads.scope,
        flow_limits=ops.flow_limits,
        flow_limits_schema=ops.flow_limits_schema,
    )


def _criteria_checks(
    flow: Flow, call: Call
) -> tuple[CommandSpec, ...] | None:
    """Wirksame Prüfbefehle für die Startprüfung der Kriterien;
    ``None`` bei Abläufen ohne Vorlauf. Fehlt die Projekttabelle, hat
    kein Befehl einen Eintrag. Ungültige Konfiguration meldet der
    Vorlauf wie bisher."""
    if not any(b.do == PREFLIGHT for b in flow.bindings.values()):
        return None
    if call.checks is not None:
        return call.checks
    root = Path.cwd()
    try:
        (root / CONFIG_FILE).stat()
        if not _has_preflight_table(root):
            return ()
        return load_preflight_config(root).checks
    except FileNotFoundError:
        return ()
    except (OSError, OverflowError, PreflightConfigError):
        return None


def _has_preflight_table(root: Path) -> bool:
    table: object = read_toml(root / CONFIG_FILE)
    for key in CONFIG_TABLE.split("."):
        if not isinstance(table, dict) or key not in table:
            return False
        table = table[key]
    return True


def _check(process, root: Path, spec: CommandSpec) -> CommandResult:
    """Container-Ergebnis in den Vorlaufbericht übersetzen."""
    result = process(
        list(spec.argv), stdin="", cwd=root, timeout_s=spec.timeout_s,
    )
    code = result.exit_code
    detail = _exit_detail(
        code if code is not None else -1,
        result.stdout + result.stderr + (result.error or ""),
    )
    return CommandResult(
        spec.name, spec.argv,
        "pass" if result.status is TurnStatus.OK else "fail",
        code, detail, omitted=False, added=spec.added,
    )


def _finalizer(values: dict) -> RepositoryFinalizer:
    target = Path(values["target_workdir"]).resolve()
    try:
        git_identity(target)
        return RepositoryFinalizer(
            **{**values, "target_workdir": target}
        )
    except (ValueError, FinalizationFailure) as exc:
        raise ValueError(f"finalization: {exc}") from exc


def _execute(action) -> None:
    try:
        document = action()
    except SourceHaltError as exc:
        Console(stderr=True).print_json(data={"error": str(exc)})
        raise typer.Exit(code=2) from exc
    except PreflightOptionError as exc:
        _abort(f"Aufruf ungültig: {exc}")
    except PreflightConfigError as exc:
        _abort(f"Vorlauf-Konfiguration ungültig: {exc}")
    except _ERRORS as exc:
        _abort(str(exc))
    Console().print_json(data=document)


def _abort(message: str) -> None:
    Console(stderr=True).print(
        Text(message, style="red"), soft_wrap=True
    )
    raise typer.Exit(code=2)
