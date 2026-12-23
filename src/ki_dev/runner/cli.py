"""Zusammenstellung der Paket-Befehle über den einen Ausführer.

Dieser CLI-Einstieg steckt Paket-Ops, Katalog und Executoren ein;
der Ausführer selbst bleibt unabhängig von dieser Zusammenstellung.
"""

from __future__ import annotations

import os
import sys
import uuid
from contextlib import chdir
from dataclasses import asdict
from functools import partial
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.text import Text

from ki_dev.deltas import (
    capture_git_ref,
    capture_media_refs,
)
from ki_dev.deltas.beads_changes import beads_store_exists
from ki_dev.flow.model import Flow
from ki_dev.flow_ops.review import package_ops as package_ops
from ki_dev.handoff.assemble import assemble_runner
from ki_dev.handoff.boundary import progress
from ki_dev.handoff.cli_errors import ERRORS, REJECTED_INPUT
from ki_dev.handoff.container_check import container_check
from ki_dev.handoff.options import PreflightValues, preflight_request
from ki_dev.handoff.package import PackageOps
from ki_dev.handoff.rendering import Rendering
from ki_dev.handoff.setup_check import check_lengths, check_setup
from ki_dev.handoff.turn import bind_package
from ki_dev.ops.checks import PREFLIGHT
from ki_dev.ops.checks.base import check_base
from ki_dev.ops.checks.options import PreflightOptionError
from ki_dev.ops.checks.preflight import PreflightConfigError
from ki_dev.ops.checks.source import command_specs
from ki_dev.ops.context.beads_reader import read_issue
from ki_dev.ops.context.beads_scope import read_set
from ki_dev.ops.context.blocks import next_step_lines
from ki_dev.ops.git.finalizer import RepositoryFinalizer
from ki_dev.ops.git.identity import git_identity
from ki_dev.ops.git.run_base import finalization_base
from ki_dev.ops.git.support import FinalizationFailure
from ki_dev.run_paths import default_runs_dir
from ki_dev.run_store import RunStore
from ki_dev.runner.adapter_option import ADAPTER, apply, resolve
from ki_dev.runner.answer_dialog import ask_answer
from ki_dev.runner.container import start_container
from ki_dev.runner.give_up import give_up
from ki_dev.runner.history import run_history, status_document
from ki_dev.runner.ignored_files import copy_ignored_files
from ki_dev.runner.input_exit import InputRejections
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
    run_flow_limits,
    snapshot,
)
from ki_dev.runner.role_worktree import check_no_worktree_roles
from ki_dev.runner.start_manifest import start_manifest
from ki_dev.runner.status_wait import WAIT, wait_until_released
from ki_dev.runs_dirs import register_start
from ki_dev.runtime_handover import (
    RUNS_DIR,
    RuntimeHandoverError,
    hand_over,
)
from ki_dev.runtime_version import recorded_runtime

RUNS = Annotated[Path | None, typer.Option("--runs-dir")]
START_RUNS = Annotated[Path | None, typer.Option(
    "--runs-dir",
    help="Laufordner; wird in DATA/runs-dirs eingetragen (DATA: "
    "XDG_DATA_HOME/ki-dev, sonst ~/.local/share/ki-dev). Laufende "
    "Läufe älterer Versionen dort von Hand eintragen, je Zeile ein "
    "absoluter Pfad.",
)]


def commands(flow: Flow, path: Path) -> typer.Typer:
    """Start, Status, Verlauf; das Paket wird zuerst geladen."""
    ops = bind_package(flow)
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
        runs_dir: START_RUNS = None,
    ) -> None:
        """Neuen Lauf für BEAD starten."""
        def begin(rejected):
            return start_run(
                flow, ops, bead_id, profile, run_id, runs_dir,
                adapter=adapter, rejected=rejected,
            )

        _execute(begin)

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
        _execute(lambda rejected: _continue_run(
            flow, ops, _resolved_store(run_id, runs_dir), rejected,
            profile=profile, answer=answer, accept_beads=accept_beads,
            reconcile_result=reconcile_result,
            preflight=PreflightValues(
                preflight_args or [], preflight_skip or [],
            ),
            adapter=adapter, abandon=abandon_interrupted,
        ))

    @app.command("answer")
    def answer_run(
        ctx: typer.Context, run_id: str, runs_dir: RUNS = None,
    ) -> None:
        """Halt im Terminal beantworten und den Lauf fortsetzen.

        Fragt Ereignis, Pflichtfelder und Fragen ab; danach wie
        resume --answer, in der Runtime-Version des Laufs."""
        def reply(rejected):
            store = _resolved_store(run_id, runs_dir)
            answer = ask_answer(flow, store, next_step_lines)
            options = (
                [] if runs_dir is None else [RUNS_DIR, str(runs_dir)]
            )
            hand_over(
                [ctx.obj, "resume", run_id, "--answer", answer,
                 *options],
                (run_id, runs_dir), os.environ, sys.prefix,
            )
            return _continue_run(
                flow, ops, store, rejected, answer=answer
            )

        _execute(reply)

    @app.command()
    def status(run_id: str, runs_dir: RUNS = None, wait: WAIT = None):
        """Status und Verbrauch lesen, ohne Executor-Aufruf.

        Mit --wait erst bei Halt, Abbruch oder Ende. Nach Ablauf der
        Sekunden Exit 0, Stand running oder quota_waiting."""
        def read(_):
            store = RunStore(runs_dir or default_runs_dir(), run_id)
            if wait is not None:
                wait_until_released(store, wait)
            return status_document(store)
        _execute(read)

    @app.command("give-up")
    def give_up_run(run_id: str, runs_dir: RUNS = None) -> None:
        """Angehaltenen Lauf ohne Ergebnis beenden.

        Er lässt sich danach nicht fortsetzen und hält kein
        Agent-Image mehr."""
        _execute(lambda _: give_up(
            flow, ops.model,
            RunStore(runs_dir or default_runs_dir(), run_id),
        ))

    @app.command()
    def history(run_id: str, runs_dir: RUNS = None) -> None:
        """Runden, Tests, Review und Abschluss des Laufs zeigen."""
        try:
            lines = run_history(
                RunStore(runs_dir or default_runs_dir(), run_id)
            )
        except ERRORS as exc:
            _abort(str(exc))
        for line in lines:
            print(line)

    return app


def start_run(
    flow: Flow, ops: PackageOps, bead_id: str, profile_name: str,
    run_id: str | None, runs_dir: Path | None,
    *, adapter: list[str] | None = None,
    rejected: InputRejections | None = None,
) -> dict:
    """Profil prüfen und den Paket-Ausführer vollständig verbinden.

    ``runs_dir`` ``None``: Standardordner ohne Eintrag in die Liste.
    """
    profile = load_profile(profile_path(profile_name))
    manifest = start_manifest(profile, sys.prefix)
    runs_dir = _registered_runs_dir(runs_dir, manifest)
    validate_params(profile.params, flow.bindings)
    overrides = resolve(adapter or [], profile.roles)
    roles = {
        operation.role
        for state in flow.states.values()
        for operation in state.operations
        if operation.do not in flow.bindings
        and operation.role is not None
    }
    for role in sorted(roles - profile.roles.keys()):
        raise ProfileError(f"{role}: required")
    check_no_worktree_roles(
        flow, apply(profile, overrides).roles, profile.container)
    image, process = start_container(profile.container, os.environ)
    store = RunStore(runs_dir.resolve(), run_id or uuid.uuid4().hex)
    saved_profile = snapshot(profile)
    with chdir(profile.workdir.resolve()):
        copy_ignored_files(profile.ignored_files, Path.cwd())
        check_setup(flow, Path.cwd(), bool(profile.tests))
        issue = read_issue(bead_id, Path.cwd())
        check_lengths(flow, bead_id, Path.cwd())
        run_base = _run_base(flow, profile, Path.cwd())
        runner, rendering = _runner(
            flow, apply(profile, overrides), store, issue,
            ops=ops, image=image, rejected=rejected,
        )
        rendering.use_flow_limits(run_flow_limits(profile, runner))
        prepare_run(store, process, profile.prepare, Path.cwd())
        check_base(
            {binding.do for binding in flow.bindings.values()},
            command_specs(profile.tests, DEFAULT_CHECK_TIMEOUT_S),
            Path.cwd(), progress,
            partial(container_check, process) if process else None,
            parallel=profile.preflight_parallel,
        )
        data = {
            "profile": saved_profile,
            "adapter_overrides": overrides,
            "bead_id": issue.id or bead_id,
            "run_base": run_base,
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
            data, limits=limits(profile), manifest_extra=manifest,
        )
    return status_document(store)


def _run_base(flow: Flow, profile: Profile, workdir: Path) -> object:
    """Laufbasis; mit git.freeze der Vorfahre auf target_ref."""
    head = capture_git_ref(workdir).value
    if "git.freeze" in {b.do for b in flow.bindings.values()}:
        head = finalization_base(
            workdir, profile.finalization["target_ref"], head
        )
    if not beads_store_exists(workdir):
        return head
    refs = asdict(capture_media_refs(workdir))
    refs["git"]["value"] = head
    return refs


def _registered_runs_dir(runs_dir: Path | None, manifest: dict) -> Path:
    """Laufordner; ein angegebener steht danach in der Liste."""
    if runs_dir is None:
        return default_runs_dir()
    notice = register_start(
        os.environ, runs_dir, recorded_runtime(manifest)
    )
    if notice is not None:
        Console(stderr=True).print(Text(notice), soft_wrap=True)
    return runs_dir


def _resolved_store(run_id: str, runs_dir: Path | None) -> RunStore:
    return RunStore((runs_dir or default_runs_dir()).resolve(), run_id)


def _continue_run(
    flow: Flow, ops: PackageOps, store: RunStore,
    rejected: InputRejections, *,
    profile: str | None = None, answer: str | None = None,
    accept_beads: str | None = None,
    reconcile_result: Path | None = None,
    preflight: PreflightValues | None = None,
    adapter: list[str] | None = None, abandon: bool = False,
) -> dict:
    """Gemeinsame Fortsetzung von ``resume`` und ``answer``."""
    extra, skip = preflight_request(
        preflight or PreflightValues([], []),
        any(b.do == PREFLIGHT for b in flow.bindings.values()),
    )
    return resume_run(
        flow, store, profile, answer, accept_beads, reconcile_result,
        build=partial(_runner, ops=ops, vet=False, rejected=rejected),
        adapter=adapter, abandon=abandon,
        read_issue=read_issue, next_step_lines=next_step_lines,
        extra=extra, skip=skip,
    )


def _runner(
    flow: Flow, profile: Profile, store: RunStore, issue, **options,
) -> tuple[PackageRunner, Rendering]:
    """Beads-Leser, Executoren und Finalisierung einstecken."""
    return assemble_runner(
        flow, profile, store, issue, read_issue=read_issue,
        executors=executors, finalizer=_finalizer, **options,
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
    rejected = InputRejections(REJECTED_INPUT)
    try:
        document = action(rejected)
    except SourceHaltError as exc:
        Console(stderr=True).print_json(data={"error": str(exc)})
        raise typer.Exit(code=2) from exc
    except PreflightOptionError as exc:
        _abort(f"Aufruf ungültig: {exc}")
    except PreflightConfigError as exc:
        _abort(f"Vorlauf-Konfiguration ungültig: {exc}")
    except (*ERRORS, RuntimeHandoverError) as exc:
        _abort(str(exc))
    Console().print_json(data=document)
    rejected.choose_exit()


def _abort(message: str) -> None:
    Console(stderr=True).print(
        Text(message, style="red"), soft_wrap=True
    )
    raise typer.Exit(code=2)
