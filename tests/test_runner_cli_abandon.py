"""Abgebrochenen Aufruf ohne Änderung fortsetzen
(--abandon-interrupted)."""

import json
from dataclasses import asdict, replace
from types import SimpleNamespace

import pytest

from ki_dev.adapter.executors import (
    ExecutorSpec,
    Measure,
    TurnResult,
    TurnStatus,
)
from ki_dev.adapter.mock import MockAnswers
from ki_dev.deltas import ChangeMedium, VcsRef, capture_worktree_ref
from ki_dev.flow.model import load_flow
from ki_dev.flow_ops.review.model import FinalizationModel
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner import abandon, cli
from ki_dev.runner.bound import BoundOperations
from ki_dev.runner.call_ledger import CallLedger
from ki_dev.runner.history import run_history
from ki_dev.runner.package import PackageRunner
from ki_dev.usage_accounting import UPPER_BOUND_NOTE
from tests.finalize_helpers import finalization_catalog
from tests.test_runner_cli_package import invoke, profile
from tests.test_runner_cli_package import project as project_fixture
from tests.test_runner_dispatch_budget import USAGE

CLAUDE = ExecutorSpec(
    "claude", "claude-cli", frozenset({Measure.BUDGET})
)
FAKE = ExecutorSpec("fake", "fake", frozenset({Measure.BUDGET}))
UNMETERED = ExecutorSpec("fake", "fake", frozenset({Measure.CALLS}))
COST = {**USAGE, "cost_usd": 0.1}


@pytest.fixture
def project(tmp_path, monkeypatch):
    return project_fixture.__wrapped__(tmp_path, monkeypatch)


def interrupted(tmp_path, project, monkeypatch, spec, *, limits=""):
    """Lauf in uncertain nach KeyboardInterrupt im ersten Aufruf."""
    original = MockAnswers.ask
    calls = []

    def ask(self, request):
        if not calls and not getattr(ask, "crashed", False):
            ask.crashed = True
            raise KeyboardInterrupt()
        calls.append(request)
        answer = original(self, request)
        self.last_result = TurnResult(
            TurnStatus.OK, 0, answer, "", (), 0.0, usage=COST,
        )
        return answer

    monkeypatch.setattr(MockAnswers, "ask", ask)
    factory = cli.executors

    def booked(*args, **kwargs):
        agents = factory(*args, **kwargs)
        for agent in agents.values():
            agent.spec = spec
        return agents

    monkeypatch.setattr(cli, "executors", booked)
    path = profile(tmp_path, project)
    # Eigene Rollengrenzen, abweichend vom Standard 1.0: die
    # Obergrenze stammt aus der Rolle des abgebrochenen Aufrufs.
    path.write_text(path.read_text().replace(
        "[limits]\n", f"[limits]\n{limits}"
    ).replace(
        "[worker]\n", "[worker]\nmax_budget_usd = 0.7\n"
    ).replace(
        "[review]\n", "[review]\nmax_budget_usd = 0.4\n"
    ))
    invoke(tmp_path, "start", "x-1", "--profile", str(path),
           "--run-id", "r7")
    result = invoke(tmp_path, "resume", "r7")
    assert json.loads(result.stdout)["status"] == "uncertain"
    return calls, RunStore(tmp_path / "runs", "r7")


def results(store):
    return list((store.run_dir / "calls").glob("*-result.json"))


def test_unchanged_claude_call_runs_again_once(
    tmp_path, project, monkeypatch,
):
    calls, store = interrupted(tmp_path, project, monkeypatch, CLAUDE)
    call_id = store.load_record()["pending"]["call_id"]
    plain = invoke(tmp_path, "resume", "r7")
    assert plain.exit_code != 0
    assert "--reconcile-result" in plain.output
    assert calls == []

    result = invoke(tmp_path, "resume", "r7", "--abandon-interrupted")

    assert result.exit_code == 0, result.output
    document = json.loads(result.stdout)
    assert document["status"] == "finished"
    assert len(calls) == 2  # Worker genau einmal erneut, dann Review
    usage = document["usage"]
    assert usage["upper_bound_calls"] == [{
        "call_id": call_id, "cost_usd": 0.7, "note": UPPER_BOUND_NOTE,
    }]
    assert usage["gaps"] == []
    assert usage["cost_usd"] == pytest.approx(0.9)
    assert usage["tokens"] == 60  # nur die beiden gemessenen Aufrufe
    booked = json.loads(
        (store.run_dir / "calls" / f"{call_id}-result.json").read_text()
    )
    assert booked["upper_bound"] == {"cost_usd": 0.7}
    assert any(UPPER_BOUND_NOTE in line for line in run_history(store))


def test_ledger_books_upper_bound_without_gap(tmp_path):
    store = RunStore(tmp_path, "r1")
    store.initialize({"package": "p", "digest": "d"})
    ledger = CallLedger(store)
    ledger.reserve("op-1-a", "op-1", True, "claude-cli")
    ledger.abandon("op-1-a", 1.5)
    ledger.reserve("op-2-b", "op-2", True, "claude-cli")
    ledger.finish("op-2-b", TurnResult(
        TurnStatus.OK, 0, "", "", (), 0.0, usage=COST,
    ), None)

    totals = ledger.totals()

    assert totals["calls"] == 2
    assert totals["gaps"] == []
    assert totals["cost_usd"] == pytest.approx(1.6)
    assert totals["tokens"] == 30
    assert [c["call_id"] for c in totals["upper_bound_calls"]] == [
        "op-1-a"
    ]
    report = {c.call_id: c for c in ledger.usage_report().calls}
    assert report["op-1-a"].counts == {}  # weder 0 noch geschätzt
    assert report["op-1-a"].upper_bound_usd == 1.5
    assert "external_effect_unknown" not in report["op-1-a"].gaps


def test_upper_bound_reaches_claude_cost_limit(
    tmp_path, project, monkeypatch,
):
    calls, store = interrupted(
        tmp_path, project, monkeypatch, CLAUDE,
        limits="max_claude_cost_usd = 0.7\n",
    )
    result = invoke(tmp_path, "resume", "r7", "--abandon-interrupted")
    assert result.exit_code == 0, result.output
    document = json.loads(result.stdout)
    assert document["status"] == "stopped"
    assert "Claude-Kostengrenze erreicht" in document["reason"]
    assert calls == []


def test_changed_worktree_is_rejected(tmp_path, project, monkeypatch):
    calls, store = interrupted(tmp_path, project, monkeypatch, CLAUDE)
    before = store.record_path.read_bytes()
    (project / "neu.txt").write_text("geändert\n")
    result = invoke(tmp_path, "resume", "r7", "--abandon-interrupted")
    assert result.exit_code != 0
    assert "tree" in result.output
    assert "--reconcile-result" in result.output
    assert store.record_path.read_bytes() == before
    assert results(store) == []
    assert calls == []


def test_other_provider_has_no_upper_bound(
    tmp_path, project, monkeypatch,
):
    calls, store = interrupted(tmp_path, project, monkeypatch, FAKE)
    result = invoke(tmp_path, "resume", "r7", "--abandon-interrupted")
    assert result.exit_code != 0
    assert "Obergrenze unbestimmbar" in result.output
    assert store.load_record()["status"] == "uncertain"
    assert results(store) == []
    assert CallLedger(store).totals()["gaps"]
    assert calls == []


def test_missing_base_is_rejected(tmp_path, project, monkeypatch):
    calls, store = interrupted(tmp_path, project, monkeypatch, CLAUDE)
    for path in (store.run_dir / "worktree-turns").glob("*.json"):
        path.unlink()
    result = invoke(tmp_path, "resume", "r7", "--abandon-interrupted")
    assert result.exit_code != 0
    assert "Arbeitsbaum-Basis fehlt" in result.output
    assert "n938.2" in result.output
    assert store.load_record()["status"] == "uncertain"
    assert results(store) == []


def test_operation_without_role_names_missing_agent_call(tmp_path):
    flow = load_flow("implement")

    def crash(*_args):
        raise KeyboardInterrupt()

    specs = finalization_catalog()
    for name in ("checks.preflight", "checks.final"):
        specs[name] = specs["git.verify"]
    specs["git.integrate"] = replace(
        specs["git.integrate"], execute=crash,
        input_schema={"type": "array"},
    )
    store = RunStore(tmp_path / "runs", "r1")
    run = PackageRunner(
        flow, BoundOperations(flow.bindings, specs), store,
        model=FinalizationModel, turns=lambda _: {},
    )
    data = {key: {} for key in flow.bindings["integrate"].input}
    with pytest.raises(KeyboardInterrupt):
        run.start(data, "implement.integrate")
    resumed = PackageRunner(
        flow, run.operations, store, model=FinalizationModel,
        turns=run.turns,
    )
    assert resumed.resume()["status"] == "uncertain"

    with pytest.raises(RunStoreError) as error:
        resumed.abandon(abandon.abandon_interrupted(tmp_path))

    assert "ohne Agentenaufruf" in str(error.value)
    assert "--reconcile-result" in str(error.value)
    assert "n938.2" not in str(error.value)
    assert store.load_record()["status"] == "uncertain"
    assert not (store.run_dir / "worktree-turns").exists()


def test_unmetered_call_continues_without_bound(
    tmp_path, project, monkeypatch,
):
    calls, store = interrupted(
        tmp_path, project, monkeypatch, UNMETERED
    )
    result = invoke(tmp_path, "resume", "r7", "--abandon-interrupted")
    assert result.exit_code == 0, result.output
    document = json.loads(result.stdout)
    assert document["status"] == "finished"
    assert "upper_bound_calls" not in document["usage"]
    assert all("upper_bound" not in json.loads(p.read_text())
               for p in results(store))


def test_status_names_both_commands(tmp_path, project, monkeypatch):
    interrupted(tmp_path, project, monkeypatch, CLAUDE)
    document = json.loads(invoke(tmp_path, "status", "r7").stdout)
    assert document["next"] == (
        "ki-dev -f implement resume r7 --reconcile-result DATEI"
    )
    assert document["next_unchanged"] == (
        "ki-dev -f implement resume r7 --abandon-interrupted"
    )


def test_other_status_is_rejected(tmp_path, project, monkeypatch):
    interrupted(tmp_path, project, monkeypatch, CLAUDE)
    invoke(tmp_path, "resume", "r7", "--abandon-interrupted")
    result = invoke(tmp_path, "resume", "r7", "--abandon-interrupted")
    assert result.exit_code != 0
    assert "Lauf wartet nicht auf einen Abgleich" in result.output


@pytest.mark.parametrize("option", [
    ["--answer", "{}"], ["--profile", "default"],
    ["--accept-beads", "c1"], ["--reconcile-result", "r.json"],
    ["--adapter", "mock"], ["--preflight-skip", "unit=Grund"],
])
def test_mixed_options_are_rejected(
    tmp_path, project, monkeypatch, option,
):
    calls, store = interrupted(tmp_path, project, monkeypatch, CLAUDE)
    before = store.record_path.read_bytes()
    result = invoke(
        tmp_path, "resume", "r7", "--abandon-interrupted", *option
    )
    assert result.exit_code != 0
    assert "nicht mit" in result.output
    assert store.record_path.read_bytes() == before
    assert calls == []


def _beads_runner(tmp_path, monkeypatch, start):
    """Beads-Schreibrolle mit Basis; Arbeitsbaum unverändert."""
    store = RunStore(tmp_path / "runs", "r1")
    store.initialize({"package": "p", "digest": "d"})
    workdir = tmp_path / "work"
    store.write_turn_base(
        "worktree", "op-1", capture_worktree_ref(workdir)
    )
    if start is not None:
        store.write_turn_base(
            "beads", "op-1", asdict(VcsRef(ChangeMedium.BEADS, start))
        )
    monkeypatch.setattr(abandon, "beads_access", lambda *_: "write")
    monkeypatch.setattr(abandon, "data_base", lambda _: "basis")
    monkeypatch.setattr(abandon, "capture_beads_ref", lambda _: VcsRef(
        ChangeMedium.BEADS, "c2"
    ))
    booked = []
    runner = SimpleNamespace(
        store=store, flow=None, state="s", data={}, status="uncertain",
        model=SimpleNamespace(pending={"id": "op-1", "call_id": "x"}),
        effects=SimpleNamespace(
            abandon_call=lambda *a: booked.append(a)
        ),
    )
    return runner, workdir, booked


@pytest.mark.parametrize("start,detail", [
    ("c1", "beads"), (None, "Beads-Basis fehlt"),
])
def test_changed_beads_are_rejected(
    tmp_path, project, monkeypatch, start, detail,
):
    runner, workdir, booked = _beads_runner(
        tmp_path, monkeypatch, start
    )
    with pytest.raises(RunStoreError) as error:
        abandon.abandon_interrupted(workdir)(runner)
    assert detail in str(error.value)
    assert "--reconcile-result" in str(error.value)
    assert booked == []


def test_unchanged_beads_pass(tmp_path, project, monkeypatch):
    runner, workdir, _ = _beads_runner(tmp_path, monkeypatch, "c2")
    assert abandon.changed_parts(runner, "op-1", workdir) == []
