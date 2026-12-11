"""Profil und gebuchte Executoren für Verbrauchstests."""

import json
from dataclasses import replace

from ki_dev.adapter.mock import MockAnswers
from ki_dev.flow_ops.review.model import FinalizationModel
from ki_dev.handoff.turn import bind_package
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.run_store import RunStore
from ki_dev.runner import cli
from ki_dev.runner.bound import BoundOperations
from ki_dev.runner.call_ledger import CallLedger
from ki_dev.runner.dispatch import Dispatch
from ki_dev.runner.meter import Meter
from ki_dev.runner.package import PackageRunner
from tests.executor_specs import LOCAL
from tests.test_runner_dispatch import (
    FLOW,
    Inbox,
    _answer,
    _catalog,
    _read,
)
from tests.test_runner_dispatch_budget import Booked

BINDING = {
    "bead_id": "ki-dev-ablauf-wu0.3.8",
    "task_revision": "rev-1",
    "family_id": "ki-dev-ablauf-wu0.3",
    "family_revision": "rev-1",
    "parent_bead_id": "ki-dev-ablauf-wu0.3",
}
TURN_TOKENS = 30


def write_profile(tmp_path, **extra):
    path = tmp_path / "profile.toml"
    raw = {
        "workdir": str(tmp_path),
        "access_profile": "write",
        "worker": {"executor": "mock"},
        "review": {"executor": "mock"},
        "finalization": {
            "target_workdir": str(tmp_path),
            "target_ref": "refs/heads/main",
            "commit_message": "Abschluss",
        },
        **extra,
    }
    lines = [
        f"{key} = {json.dumps(value)}"
        for key, value in raw.items() if not isinstance(value, dict)
    ]
    for key, value in raw.items():
        if isinstance(value, dict):
            lines.append(f"[{key}]")
            lines.extend(
                f"{field} = {json.dumps(item)}"
                for field, item in value.items()
            )
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def connect_runner(monkeypatch, worker=None, review=None):
    """Nur äußere Projektzugriffe und Executor-Aufbau ersetzen."""
    monkeypatch.setattr(cli, "read_issue", lambda *_: BeadInput(
        id=BINDING["bead_id"], title="Auftrag", description="D",
    ))
    monkeypatch.setattr(cli, "beads_store_exists", lambda _: False)
    monkeypatch.setattr(cli, "capture_git_ref", lambda _: Ref())

    def build(flow, profile, store, issue, **kwargs):
        agents = {
            None: Inbox(),
            "worker": worker() if worker else Booked(["done"]),
            "review": (
                review() if review
                else MockAnswers(LOCAL, [_answer("PASS")])
            ),
        }
        for executor in agents.values():
            if isinstance(executor, Booked):
                executor.store = store
        dispatch = Dispatch(
            flow, agents, render=lambda h: h.attempt, read=_read,
            workdir=profile.workdir, store=store,
            meter=Meter(store, agents), ledger=CallLedger(store),
        )
        return PackageRunner(
            flow, BoundOperations(flow.bindings, _catalog()), store,
            model=FinalizationModel, turns=dispatch,
        ), Rendering()

    monkeypatch.setattr(cli, "_runner", build)
    return build


class Rendering:
    """Darstellung ohne Übergabetexte; sie nimmt nur die Grenzen."""

    flow_limits: dict = {}

    def use_flow_limits(self, flow_limits):
        self.flow_limits = flow_limits


class Ref:
    value = "refs/heads/main"


def start_profile(tmp_path, path, run_id="run-a"):
    return cli.start_run(
        FLOW, bind_package(FLOW), BINDING["bead_id"], str(path),
        run_id, tmp_path / "runs",
    )


def usage_store(tmp_path, run_id="run-a"):
    return RunStore(tmp_path / "runs", run_id)


def sessions(report):
    return {
        (call.attribution.role, call.attribution.session_id)
        for call in report.calls if call.total
    }


def booked_session(session_id, events):
    executor = SessionBooked(events)
    executor.session_id = session_id
    return executor


class SessionBooked(Booked):
    """Booked mit zusammenpassender Sitzungskennung im Nachweis."""

    def ask(self, request):
        answer = super().ask(request)
        self.last_result = replace(
            self.last_result,
            usage_event=replace(
                self.last_result.usage_event, session_id=self.session_id
            ),
        )
        return answer
