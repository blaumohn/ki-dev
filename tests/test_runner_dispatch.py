"""Übergaben im einen Ausführer (ki-dev-ablauf-ige.6.1–6.3).

Derselbe Ablauf läuft mit Agenten (hier mock) ohne Halt bis zum Ende;
mit dem Boten hält er in ``awaiting_input`` und setzt mit der Antwort
fort. Ein neuer Lauf im selben Protokoll beginnt
mit ``lauf --@start--> lauf``.
"""

from __future__ import annotations

import copy
import json

import pytest

from ki_dev.adapter.contract import AnswerPending
from ki_dev.adapter.executors import Effort
from ki_dev.adapter.executors.contract import TurnStatus
from ki_dev.adapter.executors.quota_contract import (
    QuotaMeasurement,
    QuotaStatus,
)
from ki_dev.adapter.mock import MockAnswers
from ki_dev.flow.binding import OperationSpec
from ki_dev.flow.model import parse_flow, read_raw
from ki_dev.flow_ops.review.model import FinalizationModel
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner.bound import BoundOperations
from ki_dev.runner.call_schema import role_of
from ki_dev.runner.dispatch import Dispatch
from ki_dev.runner.events import check_conformance
from ki_dev.runner.package import PackageRunner
from ki_dev.runner.protocol import RUN_DOC
from tests.agent_session_factory import agent_session
from tests.executor_specs import LOCAL, spec_for
from tests.finalize_helpers import finalization_catalog


def _flow():
    """implement mit einem Vorlauf, dessen Tatsachen in die
    Laufdaten gehen."""
    raw = copy.deepcopy(read_raw("implement"))
    raw["op"]["checks"]["output"] = {"facts": ["facts"]}
    return parse_flow(raw)


FLOW = _flow()


def _catalog(facts=("full_checks",)):
    def checks(run_base):
        return {"event": "checks_passed", "facts": list(facts)}

    spec = OperationSpec(
        checks, {"type": "array", "maxItems": 1}, {"type": "object"}
    )
    return {
        **finalization_catalog(),
        "checks.preflight": spec,
        "checks.final": spec,
    }


def _read(handoff, answer):
    """Antwort → Ereignis."""
    value = json.loads(answer)
    assert value["attempt"] == handoff.attempt
    return {}, value["event"]


def _runner(tmp_path, executors, catalog=None):
    turns = Dispatch(
        FLOW,
        executors,
        render=lambda h: f"Übergabe {h.state} {h.attempt}",
        read=_read,
        workdir=tmp_path, store=RunStore(tmp_path, "b"),
    )
    return PackageRunner(
        FLOW,
        BoundOperations(FLOW.bindings, {
            **finalization_catalog(), **(catalog or _catalog()),
        }),
        RunStore(tmp_path, "b"),
        model=FinalizationModel,
        turns=turns,
    )


def _answer(event):
    return json.dumps({"attempt": "{attempt}", "event": event})


class Inbox:
    """Bote: gibt aus, antwortet erst, wenn eine Antwort vorliegt."""

    spec = LOCAL
    locks_subagents = False

    def __init__(self):
        self.answers = {}
        self.prompts = []

    def ask(self, request):
        if request.key in self.answers:
            return self.answers.pop(request.key)
        self.prompts.append(request.prompt)
        raise AnswerPending("Antwort fehlt")


def test_roles_come_from_the_flow():
    assert role_of(FLOW, "implement") == "worker"
    assert role_of(FLOW, "implement.review") == "review"
    assert role_of(FLOW, "implement.decision") is None


def test_agents_run_the_flow_to_the_end(tmp_path):
    worker = MockAnswers(LOCAL, [_answer("done"), _answer("done")])
    review = MockAnswers(LOCAL, [_answer("fix"), _answer("PASS")])
    run = _runner(tmp_path, {"worker": worker, "review": review})
    result = run.start({})
    assert result["status"] == result["state"] == "finished"
    assert [p.split()[1] for p in worker.prompts] == [
        "implement",
        "implement.correction",
    ]
    assert [p.split()[1] for p in review.prompts] == [
        "implement.review",
        "implement.review",
    ]
    attempts = [p.split()[2] for p in worker.prompts + review.prompts]
    assert attempts == ["b:1", "b:3", "b:2", "b:4"]


def test_messenger_halts_and_the_answer_resumes(tmp_path):
    inbox = Inbox()
    review = MockAnswers(LOCAL, [_answer("PASS")])
    run = _runner(tmp_path, {"worker": inbox, "review": review})
    halt = run.start({})
    assert (halt["status"], halt["state"]) == (
        "awaiting_input",
        "implement",
    )
    assert halt["attempt"] == "b:1"
    assert inbox.prompts == ["Übergabe implement b:1"]
    inbox.answers["b:1"] = _answer("done").replace("{attempt}", "b:1")
    done = run.resume()
    assert done["state"] == "finished"
    assert [(t.source, t.event) for t in done["path"]] == [
        ("implement.review", "PASS"),
        ("implement.freeze", "frozen"),
        ("implement.finalize_history", "history_finalized"),
        ("implement.verify", "final_ok"),
        ("implement.integrate", "integrated"),
    ]


def test_start_at_a_state(tmp_path):
    review = MockAnswers(LOCAL, [_answer("PASS")])
    run = _runner(tmp_path, {"worker": Inbox(), "review": review})
    result = run.start({}, "implement.preflight")
    assert result["state"] == "finished"
    assert result["path"][0].source == "implement.review"
    assert result["path"][0].event == "PASS"


def test_role_without_executor_is_a_visible_error(tmp_path):
    run = _runner(tmp_path, {"review": Inbox()})
    halt = run.start({})
    assert halt["status"] == "stopped"
    assert "kein Executor" in halt["reason"]


def _review_waits(tmp_path, catalog=None):
    """Lauf ab dem Vorlauf, der Bote hält im Review."""
    run = _runner(
        tmp_path, {"worker": Inbox(), "review": Inbox()}, catalog
    )
    halt = run.start({}, "implement.preflight")
    assert (halt["status"], halt["state"]) == (
        "awaiting_input",
        "implement.review",
    )
    return run


def test_answer_names_the_executor_in_the_log(tmp_path):
    review = MockAnswers(LOCAL, [_answer("PASS")])
    run = _runner(tmp_path, {"worker": Inbox(), "review": review})
    run.start({}, "implement.preflight")
    rows = [
        (e["state"], e["adapter"])
        for e in run.store.load_events()
        if e["region"] == "ablauf"
    ]
    assert rows == [
        ("implement.preflight", "ki-dev"),
        ("implement.review", LOCAL.name),
        *[(state, "ki-dev") for state in (
            "implement.freeze", "implement.finalize_history",
            "implement.verify", "implement.integrate",
        )],
    ]


def test_new_run_starts_again_with_fresh_operations(tmp_path):
    """again: Neubeginn im selben Protokoll; der Vorlauf läuft erneut,
    statt das Ergebnis des alten Laufs wiederzuverwenden."""
    _review_waits(tmp_path)
    artifacts = tmp_path / "b" / "artifacts"
    assert len(list(artifacts.iterdir())) == 1
    run = _review_waits_again(tmp_path)
    assert len(list(artifacts.iterdir())) == 2
    events = run.store.load_events()
    assert [e["event"] for e in events if e["region"] == "lauf"] == [
        "@start"
    ]
    # Die Regionen des Laufs beginnen neu (konform); nur der Ablauf
    # springt vom Review zurück in den Vorlauf.
    problems = check_conformance(FLOW, events, RUN_DOC)
    assert [p.split(": ")[1] for p in problems] == [
        "keine Kante implement.review --@jump--> implement.preflight"
    ]


def _review_waits_again(tmp_path):
    run = _runner(tmp_path, {"worker": Inbox(), "review": Inbox()})
    halt = run.start({}, "implement.preflight", again=True)
    assert halt["state"] == "implement.review"
    return run


def test_new_run_elsewhere_is_a_jump(tmp_path):
    _review_waits(tmp_path)
    run = _runner(tmp_path, {"worker": Inbox(), "review": Inbox()})
    run.start({}, "implement", again=True)
    events = run.store.load_events()
    jump = [i for i, e in enumerate(events) if e["event"] == "@jump"]
    assert check_conformance(FLOW, events, RUN_DOC) == [
        f"{jump[0]}: keine Kante implement.review --@jump--> implement"
    ]


@pytest.mark.parametrize("rollouts", [0, 1, 2])
def test_codex_timeout_books_rollout_and_resumes(
    tmp_path, monkeypatch, rollouts
):
    from ki_dev.adapter.executors import CodexCliAdapter
    from tests.codex_session_fixtures import (
        exec_meta,
        token_count,
        write_session,
    )
    from tests.test_codex_rollout_usage import fake_runner
    from tests.test_runner_dispatch_budget import (
        _booked_runner,
        _calls,
    )

    monkeypatch.setenv("HOME", str(tmp_path))
    root = tmp_path / ".codex/sessions"
    calls = []

    def action():
        calls.append(True)
        for number in range(rollouts):
            sid = f"new-{number}"
            write_session(root, sid, [
                exec_meta(sid), token_count(812000, 760000, 21000),
            ])

    adapter = CodexCliAdapter(runner=fake_runner(action))
    monkeypatch.setattr(
        adapter, "measure_quota",
        lambda _: QuotaMeasurement(
            QuotaStatus.MEASURED, used_percent=0.0,
            resets_at=9_999_999_999,
        ),
    )
    worker = agent_session(
        adapter, None, "gpt", Effort.LOW, spec=spec_for(adapter)
    )
    run = _booked_runner(tmp_path, {
        "worker": worker,
        "review": MockAnswers(LOCAL, [_answer("PASS")]),
    })
    halt = run.start({}, "implement")
    assert halt["status"] == "paused_interactive"
    assert "AgentTurnError" in halt["reason"]
    results = [
        json.loads(p.read_text())
        for p in _calls(tmp_path).glob("*-result.json")
    ]
    assert len(calls) == len(results) == 1
    assert results[0]["status"] == "timeout"
    if rollouts == 1:
        assert results[0]["usage"]["input_tokens"] == 52000
    else:
        assert results[0]["usage"] is None
    assert run.resume()["status"] == "paused_interactive"
    if rollouts != 1:
        halted = run.answer()
        assert halted["status"] == "uncertain"
        assert "Verbrauch eines Agentenaufrufs unbekannt" in (
            halted["reason"]
        )
    assert len(calls) == 1


@pytest.mark.parametrize("corrupt_baseline", [False, True])
def test_codex_nonzero_resume_keeps_unknown_usage_block(
    tmp_path, monkeypatch, corrupt_baseline
):
    from ki_dev.adapter.executors import CodexCliAdapter
    from tests.codex_session_fixtures import (
        SECRET,
        exec_meta,
        token_count,
        write_session,
    )
    from tests.test_codex_rollout_usage import fake_runner
    from tests.test_runner_dispatch_budget import (
        _booked_runner,
        _calls,
    )

    monkeypatch.setenv("HOME", str(tmp_path))
    root = tmp_path / ".codex/sessions"
    path = write_session(root, "resume", [
        exec_meta("resume"), token_count(1000, 800, 50),
    ])
    if corrupt_baseline:
        path.write_text(SECRET)
    calls = []

    def action():
        calls.append(True)
        write_session(root, "resume", [
            exec_meta("resume"), token_count(3000, 2500, 90),
        ])

    adapter = CodexCliAdapter(runner=fake_runner(
        action, TurnStatus.NONZERO_EXIT
    ))
    monkeypatch.setattr(
        adapter, "measure_quota",
        lambda _: QuotaMeasurement(
            QuotaStatus.MEASURED, used_percent=0.0,
            resets_at=9_999_999_999,
        ),
    )
    worker = agent_session(
        adapter, "resume", "gpt", Effort.LOW, spec=spec_for(adapter)
    )
    run = _booked_runner(tmp_path, {
        "worker": worker,
        "review": MockAnswers(LOCAL, [_answer("PASS")]),
    })
    halt = run.start({}, "implement")
    assert halt["status"] == "paused_interactive"
    assert "AgentTurnError" in halt["reason"]
    assert SECRET not in halt["reason"]
    result_path, = _calls(tmp_path).glob("*-result.json")
    result = json.loads(result_path.read_text())
    assert result["status"] == "nonzero_exit"
    assert result["usage"] is None
    assert run.resume()["status"] == "paused_interactive"
    resumed = run.answer()
    assert resumed["status"] == "uncertain"
    assert "Verbrauch eines Agentenaufrufs unbekannt" in (
        resumed["reason"]
    )
    assert calls == [True]


@pytest.mark.parametrize(
    ("method", "error"),
    [("measure", RunStoreError("messung")),
     ("reserve", OSError("reservierung"))],
)
def test_preparation_error_stops(tmp_path, monkeypatch, method, error):
    def fail(*args):
        raise error

    monkeypatch.setattr(Dispatch, method, fail)
    run = _runner(tmp_path, {"worker": Inbox()})
    halt = run.start({})
    assert halt["status"] == "stopped"
    assert halt["reason"] == f"{type(error).__name__}: {error}"


@pytest.mark.parametrize("error", [ValueError("x"), RunStoreError("y")])
def test_ask_error_stops(tmp_path, error):
    class Failing(Inbox):
        def ask(self, _request):
            raise error

    halt = _runner(tmp_path, {"worker": Failing()}).start({})
    assert halt["status"] == "stopped"
    assert halt["reason"] == f"{type(error).__name__}: {error}"
