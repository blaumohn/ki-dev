"""Zusammenstellung des Paket-Ausführers für Start und Fortsetzung.

Verbindet Profil, Paket-Ops, Übergaben und Executoren zu einem
:class:`~ki_dev.runner.package.PackageRunner`. Aufrufer ist der
CLI-Einstieg ``ki_dev.runner.cli``.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import replace
from functools import partial
from pathlib import Path

from ki_dev.adapter import manual
from ki_dev.adapter.executors import Access
from ki_dev.adapter.registry import executor_specs
from ki_dev.flow.model import Flow
from ki_dev.handoff.boundary import guideline_choice, handoff_checks
from ki_dev.handoff.cli_errors import REJECTED_INPUT
from ki_dev.handoff.container_check import container_check
from ki_dev.handoff.executor_text import handoff_text
from ki_dev.handoff.options import PreflightRequest
from ki_dev.handoff.package import Call, PackageOps
from ki_dev.handoff.projection import Package
from ki_dev.handoff.rendering import Rendering
from ki_dev.handoff.start_inputs import check_inputs
from ki_dev.handoff_limit_config import resolve_base_limit
from ki_dev.ops.checks import PREFLIGHT
from ki_dev.ops.checks.options import apply_preflight_options
from ki_dev.ops.checks.preflight import PreflightConfigError
from ki_dev.ops.checks.preflight_config import PreflightConfigMissing
from ki_dev.ops.checks.recheck import RECHECK, Recheck
from ki_dev.ops.checks.source import command_specs, resolve_preflight
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.context.beads_scope import read_set
from ki_dev.ops.context.source_refs import source_resolver
from ki_dev.ops.git.finalizer import Finalizer
from ki_dev.run_store import RunStore
from ki_dev.runner.beads import BeadsMount
from ki_dev.runner.beads_base import BeadsBase
from ki_dev.runner.call_ledger import CallLedger
from ki_dev.runner.container import container_process
from ki_dev.runner.dispatch import Dispatch
from ki_dev.runner.input_exit import InputRejections
from ki_dev.runner.meter import Meter
from ki_dev.runner.package import PackageRunner
from ki_dev.runner.profile import DEFAULT_CHECK_TIMEOUT_S, Profile
from ki_dev.runner.start_checks import first_handoff_checks
from ki_dev.runner.worktree_base import WorktreeBase
from ki_dev.xdg_paths import transcripts_dir


def assemble_runner(
    flow: Flow, profile: Profile, store: RunStore, issue,
    *, ops: PackageOps, image: str | None,
    read_issue: Callable[[str, Path], BeadInput],
    executors: Callable[..., dict],
    finalizer: Callable[[dict], Finalizer],
    extra: Mapping[str, tuple[str, ...]] | None = None,
    skip: Mapping[str, str] | None = None, vet: bool = True,
    rejected: InputRejections | None = None,
) -> tuple[PackageRunner, Rendering]:
    """Zusammenstellung für Start und Fortsetzung; nur ``vet`` (Start)
    prüft Quellen und Programme, die Kriterien die erste Übergabe.
    ``image``: festgehaltener Tag, ohne Container-Tabelle ``None``.
    Beads-Leser, Executoren und Finalisierung gibt der Aufrufer vor."""
    preflight = PreflightRequest(
        dict(extra or {}), dict(skip or {}), profile.preflight_parallel)
    process = container_process(profile.container, image)
    call = Call(
        issue, preflight=preflight,
        command_runner=(
            partial(container_check, process) if process else None),
        recheck=Recheck.from_profile(
            profile.recheck, Path.cwd(), process),
        checks=command_specs(profile.tests, DEFAULT_CHECK_TIMEOUT_S),
    )
    resolve_checks = partial(resolve_preflight, Path.cwd(), call.checks)
    if vet:
        check_inputs(flow, issue, call, resolve_checks, Path.cwd())
    if preflight.extra or preflight.skip:
        apply_preflight_options(
            resolve_checks().config, preflight.extra, preflight.skip,
        )
    call = replace(call, finalizer=finalizer(profile.finalization))
    package = Package.create(flow, ops, call, params=profile.params)
    gate = first_handoff_checks(
        flow, store.run_dir, lambda: resolve_checks().config.checks,
        profile_checks=call.checks is not None, recheck=call.recheck,
        operations=(PREFLIGHT, RECHECK),
        errors=(PreflightConfigMissing, PreflightConfigError),
    )
    rendering = Rendering(
        partial(read_issue, issue.id, Path.cwd()), flow, ops,
        guideline_choice(flow, issue),
        resolve_base_limit(flow.name, flow.base_max_chars, Path.cwd()),
        criteria_checks=gate.criteria_checks,
        missing_recheck=gate.missing_recheck, check_source=gate.source,
        checks=handoff_checks(flow, resolve_checks, preflight),
        resolve_sources=source_resolver(Path.cwd(), transcripts_dir()),
    )
    agents = executors(profile, store, process=process)
    agents[None] = manual.ManualRelay(
        manual.Inbox(store.run_dir / "inbox"),
        "human", executor_specs()["inbox"])
    beads = BeadsMount(Path.cwd(), store.run_dir)
    rejected = rejected or InputRejections(REJECTED_INPUT)
    dispatch = Dispatch(
        flow, agents,
        render=rejected.watch(
            partial(handoff_text, rendering, agents, flow, store,
                    container=process is not None)),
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
    ), rendering


def _rendered(call: Call, rendering: Rendering) -> Call:
    """Der Aufruf mit dem Vorgang, den die Übergabe gerendert hat; die
    Antwortdeutung bindet ihre Bezüge daran, ohne erneut zu lesen."""
    if rendering.subject is None:
        raise RuntimeError("Antwort ohne gerenderte Übergabe")
    return replace(call, issue=rendering.subject.issue)
