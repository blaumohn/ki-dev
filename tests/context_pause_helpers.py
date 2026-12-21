"""Testaufbau zur Pause an der Kontextgrenze: Transport-Double und
Läufe über PackageRunner, Dispatch, AgentSession und RunStore."""

from __future__ import annotations

import json
from dataclasses import replace
from functools import partial

from ki_dev.adapter.executors import Effort
from ki_dev.adapter.executors.contract import (
    ContextMeasurement,
    ContextStatus,
    Measure,
    TurnResult,
    TurnStatus,
)
from ki_dev.adapter.executors.quota_contract import (
    QuotaMeasurement,
    QuotaStatus,
)
from ki_dev.flow_ops.review.model import FinalizationModel
from ki_dev.run_store import RunStore
from ki_dev.runner.bound import BoundOperations
from ki_dev.runner.call_ledger import CallLedger
from ki_dev.runner.dispatch import Dispatch
from ki_dev.runner.meter import Meter
from ki_dev.runner.package import PackageRunner
from tests.agent_session_factory import agent_session
from tests.executor_specs import spec_for
from tests.test_runner_dispatch import FLOW, _answer, _catalog, _read

SPEC = replace(
    spec_for("claude-cli"), measures=frozenset({Measure.CONTEXT})
)
HUGE = 10**9


class Transport:
    """Nur der Transport ist ersetzt: legt Sitzungen an, antwortet der
    Reihe nach und meldet den vorgegebenen Kontext je Sitzung."""

    name = "claude-cli"
    locks_subagents = False
    answer_schema_cached = False

    def __init__(self, role, *events):
        self.role, self.events = role, list(events)
        self.requests, self.prompts, self.context = [], [], {}
        self.created, self.full = 0, False
        self.quota_asked = []

    def send_turn(self, request):
        self.requests.append(request.session_id)
        self.prompts.append(request.message)
        event = self.events.pop(0)
        if event == "crash":
            return TurnResult(
                TurnStatus.NONZERO_EXIT, 1, "", "", (), 0.0
            )
        session = request.session_id
        if session is None:
            self.created += 1
            session = f"{self.role}-{self.created}"
        attempt = request.message.splitlines()[0].split()[-1]
        answer = (
            "kein JSON"
            if event == "invalid"
            else json.loads(_answer(event))
        )
        if not isinstance(answer, str):
            answer = json.dumps({**answer, "attempt": attempt})
        return TurnResult(
            TurnStatus.OK, 0, answer, "", (), 0.0, session_id=session
        )

    def measure_context(self, session_id):
        tokens = HUGE if self.full else self.context.get(session_id, 0)
        return ContextMeasurement(ContextStatus.MEASURED, tokens)

    def measure_quota(self, session_id):
        self.quota_asked.append(session_id)
        return QuotaMeasurement(QuotaStatus.PENDING)


def pause_runner(
    tmp_path, transports, flow=FLOW, given=None, spec=SPEC
):
    """Wie ein neuer Prozess: Sitzungen kommen aus der Ablage;
    ``given`` ist eine ``session_id`` des Profils für den Worker."""
    store = RunStore(tmp_path, "pause")
    executors = {}
    for role, transport in transports.items():
        own = given if role == "worker" else None
        executors[role] = agent_session(
            transport,
            own or store.load_session(role, spec.name),
            "m",
            Effort.LOW,
            spec=spec,
            on_session=None
            if own
            else partial(store.save_session, role, spec.name),
        )
    turns = Dispatch(
        flow,
        executors,
        render=lambda h: f"renewed={h.renewed} {h.attempt}",
        read=_read,
        workdir=tmp_path,
        store=store,
        meter=Meter(store, executors),
        ledger=CallLedger(store),
    )
    return PackageRunner(
        flow,
        BoundOperations(flow.bindings, _catalog()),
        store,
        model=FinalizationModel,
        turns=turns,
    )


def pause_transports(worker, review):
    return {
        "worker": Transport("worker", *worker),
        "review": Transport("review", *review),
    }


def pause_record(tmp_path):
    return RunStore(tmp_path, "pause").load_record()


def raise_limit(run):
    """Wie ``resume --profile`` mit höherer Kontextgrenze."""
    run.model.limits["role"]["worker"]["max_context_tokens"] = 2 * HUGE
