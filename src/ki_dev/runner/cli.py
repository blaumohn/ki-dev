"""Zusammenstellung der Paket-Befehle über den einen Ausführer.

Dieser CLI-Einstieg steckt Paket-Ops, Katalog und Executoren ein;
der Ausführer selbst bleibt unabhängig von dieser Zusammenstellung.
"""

from __future__ import annotations

import os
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
from ki_dev.handoff.boundary import guideline_choice, handoff_checks
from ki_dev.handoff.options import (
    PreflightRequest,
    PreflightValues,
    preflight_request,
)
from ki_dev.handoff.package import Call, load_package_ops
from ki_dev.handoff.projection import Package
from ki_dev.handoff.rendering import Rendering
from ki_dev.handoff.turn import bind_flow
from ki_dev.handoff_limit_config import load_base_max_chars
from ki_dev.ops.checks import PREFLIGHT
from ki_dev.ops.checks.options import (
    PreflightOptionError,
    apply_preflight_options,
)
from ki_dev.ops.checks.preflight import (
    CommandSpec,
    PreflightConfigError,
)
from ki_dev.ops.checks.preflight_config import (
    DEFAULT_STAGE,
    CommandResult,
    PreflightConfigMissing,
)
from ki_dev.ops.checks.preflight_output import _exit_detail
from ki_dev.ops.checks.recheck import RECHECK, Recheck
from ki_dev.ops.checks.source import resolve_preflight
from ki_dev.ops.context.bead_input import BeadInputInvalidError
from ki_dev.ops.context.beads_reader import BeadsReadError, read_issue
from ki_dev.ops.context.beads_scope import read_set
from ki_dev.ops.context.blocks import next_step_lines
from ki_dev.ops.git.finalizer import RepositoryFinalizer
from ki_dev.ops.git.identity import git_identity
from ki_dev.ops.git.support import FinalizationFailure
from ki_dev.run_paths import default_runs_dir
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner.adapter_option import ADAPTER, apply, resolve
from ki_dev.runner.beads import BeadsMount
from ki_dev.runner.beads_base import BeadsBase
from ki_dev.runner.call_ledger import CallLedger
from ki_dev.runner.container import agent_image, container_process
from ki_dev.runner.dispatch import Dispatch, role_of
from ki_dev.runner.history import run_history, status_document
from ki_dev.runner.ignored_files import copy_ignored_files
from ki_dev.runner.input_exit import InputRejections
from ki_dev.runner.meter import Meter
from ki_dev.runner.package import PackageRunner
from ki_dev.runner.prepare import prepare_run
from ki_dev.runner.profile import (
    DEFAULT_CHECK_TIMEOUT_S,
    Profile,
    ProfileError,
    executors,
    limits,
    load_profile,
)
from ki_dev.runner.profile_params import validate_params
from ki_dev.runner.resume import (
    ABANDON,
    SourceHaltError,
    profile_path,
    resume_run,
    snapshot,
)
from ki_dev.runner.start_checks import criteria_checks, missing_recheck
from ki_dev.runner.turns import recorded_turn_path
from ki_dev.runner.worktree_base import WorktreeBase

RUNS = Annotated[Path | None, typer.Option("--runs-dir")]
_ERRORS = (ValueError, OSError, BeadsReadError, BeadInputInvalidError,
           FlowError, RunStoreError, BindingError, FinalizationFailure,
           DeltaCommandError)
_REJECTED_INPUT = (BeadInputInvalidError, PreflightConfigError)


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
        _execute(lambda rejected: start_run(
            flow, bead_id, profile, run_id,
            runs_dir or default_runs_dir(), adapter=adapter,
            rejected=rejected,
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
        abandon_interrupted: ABANDON = False,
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
        def continue_run(rejected):
            preflight = preflight_request(
                PreflightValues(
                    preflight_args or [], preflight_skip or [],
                ),
                any(b.do == PREFLIGHT for b in flow.bindings.values()),
            )
            return resume_run(
                flow, RunStore(
                    (runs_dir or default_runs_dir()).resolve(), run_id
                ), profile, answer, accept_beads, reconcile_result,
                build=partial(_runner, vet=False, rejected=rejected),
                adapter=adapter, abandon=abandon_interrupted,
                read_issue=read_issue, next_step_lines=next_step_lines,
                extra=preflight.extra, skip=preflight.skip,
            )

        _execute(continue_run)

    @app.command()
    def status(run_id: str, runs_dir: RUNS = None) -> None:
        """Status und Verbrauch lesen, ohne Executor-Aufruf."""
        _execute(lambda _: status_document(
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
    rejected: InputRejections | None = None,
) -> dict:
    """Profil prüfen und den Paket-Ausführer vollständig verbinden."""
    profile = load_profile(profile_path(profile_name))
    validate_params(profile.params, flow.bindings)
    overrides = resolve(adapter or [], profile.roles)
    image = (agent_image(profile.container, os.environ)
             if profile.container is not None else None)
    process = container_process(profile.container, image)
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
        copy_ignored_files(profile.ignored_files, Path.cwd())
        issue = read_issue(bead_id, Path.cwd())
        runner = _runner(
            flow, apply(profile, overrides), store, issue,
            image=image, rejected=rejected,
        )
        prepare_run(store, process, profile.prepare, Path.cwd())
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
        if image is not None:
            data["task"]["agent_image"] = image
        if isinstance(data["run_base"], dict):
            data["beads_base"] = data["run_base"]["beads"]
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
    *, image: str | None,
    extra: Mapping[str, tuple[str, ...]] | None = None,
    skip: Mapping[str, str] | None = None, vet: bool = True,
    rejected: InputRejections | None = None,
) -> PackageRunner:
    """Gemeinsame Zusammenstellung für Start und Fortsetzung; die
    Fortsetzung übergibt ``vet=False``: nur der Start prüft die
    Befehle der Kriterien. ``image`` ist der festgehaltene Tag des
    Laufs, ohne Container-Tabelle ``None``."""
    preflight = PreflightRequest(dict(extra or {}), dict(skip or {}))
    process = container_process(profile.container, image)
    ops = load_package_ops(flow)
    bind_flow(flow)
    call = Call(
        issue, preflight=preflight,
        command_runner=(partial(_check, process) if process else None),
        recheck=Recheck.from_profile(
            profile.recheck, Path.cwd(), process),
        checks=tuple(
            CommandSpec(item["name"], tuple(item["argv"]),
                        item.get("timeout_s", DEFAULT_CHECK_TIMEOUT_S),
                        stage=item.get("stage", DEFAULT_STAGE))
            for item in profile.tests
        ) if profile.tests else None,
    )
    resolve_checks = partial(resolve_preflight, Path.cwd(), call.checks)
    if preflight.extra or preflight.skip:
        apply_preflight_options(
            resolve_checks().config, preflight.extra, preflight.skip,
        )
    call = replace(call, finalizer=_finalizer(profile.finalization))
    package = Package.create(flow, ops, call, params=profile.params)
    rendering = Rendering(
        partial(read_issue, issue.id, Path.cwd()), flow, ops,
        guideline_choice(flow),
        load_base_max_chars(Path.cwd()),
        criteria_checks=criteria_checks(
            flow, lambda: resolve_checks().config.checks,
            operation=PREFLIGHT, missing=PreflightConfigMissing,
            invalid=PreflightConfigError,
        ) if vet else None,
        missing_recheck=missing_recheck(flow, call.recheck, RECHECK)
        if vet else False,
        checks=handoff_checks(flow, resolve_checks, preflight),
    )
    agents = executors(profile, store, process=process)
    agents[None] = manual.ManualRelay(
        manual.Inbox(store.run_dir / "inbox"),
        "human", executor_specs()["inbox"])
    beads = BeadsMount(Path.cwd(), store.run_dir)
    rejected = rejected or InputRejections(_REJECTED_INPUT)
    dispatch = Dispatch(
        flow, agents,
        render=rejected.watch(lambda h: rendering.text(
            h.state, h.data,
            h.path or recorded_turn_path(flow, store.load_events()),
            h.attempt, guards=h.guards,
            answered_handoff=isinstance(
                agents.get(role_of(flow, h.state)), manual.ManualRelay
            ),
        ) or ""),
        read=lambda h, raw: ops.read(
            _rendered(call, rendering), h, raw
        ),
        workdir=Path.cwd(), store=store, meter=Meter(store, agents),
        ledger=CallLedger(store),
        output_schemas=ops.output_schemas,
        access=Access(profile.access_profile),
        process=process, beads=beads, beads_base=BeadsBase(
            Path.cwd(), store,
            lambda: read_set(read_issue(issue.id, Path.cwd()))),
        worktree_base=WorktreeBase(Path.cwd(), store))
    return PackageRunner(
        flow, package.bound, store, model=ops.model,
        turns=dispatch, resources=beads.scope,
        flow_limits=ops.flow_limits,
        flow_limits_schema=ops.flow_limits_schema,
    )


def _rendered(call: Call, rendering: Rendering) -> Call:
    """Der Aufruf mit dem Vorgang, den die Übergabe gerendert hat; die
    Antwortdeutung bindet ihre Bezüge daran, ohne erneut zu lesen."""
    if rendering.subject is None:
        raise RuntimeError("Antwort ohne gerenderte Übergabe")
    return replace(call, issue=rendering.subject.issue)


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
    rejected = InputRejections(_REJECTED_INPUT)
    try:
        document = action(rejected)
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
    rejected.choose_exit()


def _abort(message: str) -> None:
    Console(stderr=True).print(
        Text(message, style="red"), soft_wrap=True
    )
    raise typer.Exit(code=2)
