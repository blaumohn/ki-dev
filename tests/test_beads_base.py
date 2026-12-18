"""Driftbasis nach eigenen Schreibzügen und bei fremden Änderungen."""

from dataclasses import replace

import pytest
from typer.testing import CliRunner

from ki_dev.adapter.mock import MockAnswers
from ki_dev.deltas import ChangeMedium, DeltaCommandError, VcsRef
from ki_dev.deltas.contract import BeadsDelta, BeadsIssueChange
from ki_dev.flow.model import load_flow
from ki_dev.handoff import assemble
from ki_dev.ops.checks.empty import run_delta_empty
from ki_dev.ops.checks.preflight import PreflightConfigError
from ki_dev.run_store import RunStore, RunStoreError
from ki_dev.runner import beads_base
from ki_dev.runner.beads_base import BeadsBase, beads_drift
from ki_dev.runner.handoff import Handoff
from ki_dev.runner.package import PackageRunner
from tests import test_flow_map_start as map_start
from tests.source_helpers import verbatim_sources

FLOW = load_flow("materialize")
WRITE, READ = "materialize", "materialize.review"
SCOPE = ["x-1", "x-2", "x-4"]


def _ref(value):
    return {"medium": "beads", "value": value}


@pytest.fixture
def beads(monkeypatch):
    """Aktueller Stand und geänderte Vorgänge je Grenze (B, S, N)."""
    state = {"now": "B", "changes": {}}

    def capture(_repo):
        if state["now"] is None:
            raise DeltaCommandError("Dolt nicht erreichbar")
        return VcsRef(ChangeMedium.BEADS, state["now"])

    def delta(_repo, boundary):
        key = (boundary.base.value, boundary.result.value)
        ids = state["changes"].get(key, ())
        return BeadsDelta(boundary, tuple(
            BeadsIssueChange(item, "modified") for item in ids
        ), f"Geändert: {key}")

    monkeypatch.setattr(beads_base, "capture_beads_ref", capture)
    monkeypatch.setattr(beads_base, "build_beads_delta", delta)
    return state


def _data(**extra):
    return {
        "bead_id": "x-1", "run_base": {"git": "g", "beads": _ref("B")},
        "round_base": {"git": "g", "beads": _ref("B")},
        "reviewed_refs": {"git": "g", "beads": _ref("B")},
        "beads_base": _ref("B"),
        "task": {"run_id": "r", "workdir": "/w", "access_profile": "w",
                 "beads_read_set": SCOPE},
        **extra,
    }


def _turn(tmp_path, beads, data, state=WRITE, *, start="S", now="N"):
    store = RunStore(tmp_path, "r")
    base = BeadsBase(tmp_path, store, lambda: ["x-1", "x-7"])
    handoff = Handoff(state, "r:1", data, operation="op-1")
    beads["now"] = start
    base.turn_started(FLOW, handoff)
    beads["now"] = now
    return store, base, handoff


def _drift(store, data, accepted=None, state=WRITE):
    return beads_drift(store, FLOW, state, data, {"id": "op-1"},
                       accepted, store.root)


def test_own_write_moves_base_and_keeps_task_keys(tmp_path, beads):
    beads["changes"] = {("S", "N"): ["x-1", "x-new"]}
    data = _data()
    store, base, handoff = _turn(tmp_path, beads, data)
    assert _drift(store, data) is None
    update = base.turn_finished(FLOW, handoff, data)
    assert update["beads_base"]["value"] == "N"
    assert update["task"] == {**data["task"],
                              "beads_read_set": ["x-1", "x-7"]}
    assert "run_base" not in update


def test_read_turn_keeps_base(tmp_path, beads):
    beads["changes"] = {("S", "N"): ["x-1"]}
    data = _data()
    store, base, handoff = _turn(tmp_path, beads, data, READ)
    assert store.load_turn_base("beads", "op-1") is None
    assert base.turn_finished(FLOW, handoff, data) == {}


def test_foreign_change_before_turn_is_drift(tmp_path, beads):
    beads["changes"] = {("B", "S"): ["x-2"], ("S", "N"): ["x-1"],
                        ("B", "N"): ["x-1", "x-2"]}
    data = _data()
    store, base, handoff = _turn(tmp_path, beads, data)
    with pytest.raises(RunStoreError, match="--accept-beads S"):
        _drift(store, data)
    assert base.turn_finished(FLOW, handoff, data) == {}
    with pytest.raises(RunStoreError, match="--accept-beads N"):
        beads_drift(store, FLOW, READ, data, None, None, tmp_path)


def test_accepted_turn_start_moves_all_refs(tmp_path, beads):
    beads["changes"] = {("B", "S"): ["x-2"], ("S", "N"): ["x-1"]}
    data = _data()
    store, base, handoff = _turn(tmp_path, beads, data)
    assert _drift(store, data, "S") == "x-2"
    for name in ("run_base", "round_base", "reviewed_refs"):
        assert data[name]["beads"]["value"] == "S"
    assert data["beads_base"]["value"] == "S"
    assert _drift(store, data, "S") is None
    assert base.turn_finished(FLOW, handoff, data)[
        "beads_base"]["value"] == "N"


@pytest.mark.parametrize("before", [(), ("x-4",)])
def test_parent_change_in_window_requires_now(tmp_path, beads, before):
    beads["changes"] = {("B", "S"): before, ("S", "N"): ["x-1", "x-2"]}
    data = _data()
    store, base, handoff = _turn(tmp_path, beads, data)
    with pytest.raises(RunStoreError, match="--accept-beads N"):
        _drift(store, data)
    assert base.turn_finished(FLOW, handoff, data) == {}
    _drift(store, data, "N")
    for name in ("run_base", "round_base", "reviewed_refs"):
        assert data[name]["beads"]["value"] == "N"
    assert data["beads_base"]["value"] == "N"
    assert base.turn_finished(FLOW, handoff, data) == {
        "task": {**data["task"], "beads_read_set": ["x-1", "x-7"]},
    }


def test_foreign_change_outside_scope_is_ignored(tmp_path, beads):
    beads["changes"] = {("B", "S"): ["x-9"], ("S", "N"): ["x-1"]}
    data = _data()
    store, base, handoff = _turn(tmp_path, beads, data)
    assert base.turn_finished(FLOW, handoff, data)[
        "beads_base"]["value"] == "N"
    path = store.run_dir / "messages" / "beads-ignored-S.json"
    assert '"issue_ids":["x-9"]' in path.read_text()


def test_repeated_turn_keeps_first_start(tmp_path, beads):
    data = _data()
    store, base, handoff = _turn(tmp_path, beads, data)
    beads["now"] = "later"
    base.turn_started(FLOW, handoff)
    assert store.load_turn_base("beads", "op-1")["value"] == "S"


@pytest.mark.parametrize("fail_at", ["start", "finish"])
def test_uncaptured_state_fails(tmp_path, beads, fail_at):
    data = _data()
    store = RunStore(tmp_path, "r")
    base = BeadsBase(tmp_path, store, lambda: SCOPE)
    handoff = Handoff(WRITE, "r:1", data, operation="op-1")
    if fail_at == "finish":
        base.turn_started(FLOW, handoff)
    beads["now"] = None
    with pytest.raises(RunStoreError, match="nicht erfassbar"):
        if fail_at == "start":
            base.turn_started(FLOW, handoff)
        else:
            base.turn_finished(FLOW, handoff, data)


def test_older_data_check_run_base_or_nothing(tmp_path, beads):
    store = RunStore(tmp_path, "r")
    data = _data()
    del data["beads_base"]
    beads["now"] = "N"
    beads["changes"] = {("B", "N"): ["x-1"]}
    with pytest.raises(RunStoreError, match="--accept-beads N"):
        beads_drift(store, FLOW, READ, data, None, None, tmp_path)
    data["run_base"] = "g"
    assert beads_drift(store, FLOW, READ, data, None, None,
                       tmp_path) is None


@pytest.mark.parametrize("value", ["", " ", {"value": " "}, 7])
def test_invalid_beads_base_fails_at_field(tmp_path, beads, value):
    data = _data(beads_base=value)
    with pytest.raises(RunStoreError, match="^beads_base:"):
        beads_drift(RunStore(tmp_path, "r"), FLOW, READ, data, None,
                    None, tmp_path)


@pytest.mark.parametrize("value", ["", " "])
def test_run_delta_empty_names_field_path(tmp_path, value):
    with pytest.raises(PreflightConfigError, match="run_base.beads"):
        run_delta_empty(tmp_path, {"git": "g", "beads": value})


@pytest.fixture
def project(tmp_path, monkeypatch):
    return map_start.project.__wrapped__(tmp_path, monkeypatch)


def test_agent_correction_round_keeps_run_base(
    tmp_path, project, monkeypatch
):
    """Nur die Züge der schreibenden Rolle ändern den Stand: Schreiben
    und Korrektur in materialize, Schreiben in cut."""
    monkeypatch.setattr(map_start.cli, "read_issue",
                        map_start._written(tmp_path))
    ref = map_start._refs(monkeypatch)
    ask = MockAnswers.ask

    calls = []

    def answer(agent, request):
        calls.append(request)
        ref["n"] += len(calls) % 2
        return ask(agent, request)

    monkeypatch.setattr(MockAnswers, "ask", answer)
    result = map_start._start_materialize(
        tmp_path, project, [map_start.FIX, map_start.PASS],
    )
    assert result.exit_code == 0, result.output
    record = RunStore(tmp_path / "runs", "planung").load_record()
    assert record["status"] == "finished"
    data = record["data"]
    assert data["run_base"]["beads"]["value"] == "r0"
    assert data["beads_base"]["value"] == "r3"
    assert data["task"]["access_profile"] == "write"


def test_answer_task_keeps_its_keys_and_gets_read_set():
    from ki_dev.runner.dispatch import _with_base
    update = {"task": {"run_id": "r", "note": 1}, "x": 2}
    base = {"beads_base": _ref("N"), "task": {"beads_read_set": ["a"]}}
    assert _with_base(update, base) == {
        "x": 2, "beads_base": _ref("N"),
        "task": {"run_id": "r", "note": 1, "beads_read_set": ["a"]},
    }
    assert _with_base({"x": 2}, {}) == {"x": 2}



def _delta(changes):
    """Geänderte Vorgänge je Grenze, sonst nur der Ziel-Vorgang."""
    def delta(_repo, boundary):
        key = (boundary.base.value, boundary.result.value)
        return BeadsDelta(boundary, tuple(
            BeadsIssueChange(item, "modified")
            for item in changes.get(key, ("x-1",))
        ), "Geändert")
    return delta


def _with_source(read, tmp_path):
    """Eltern ``x-0``; der erste Worker-Zug trägt die bd:-Quelle
    ``x-5`` ein."""
    def issue(*args):
        found = replace(read(*args), parent_ids=("x-0",))
        if map_start._worker_turns(tmp_path) == 0:
            return found
        return replace(found, source_refs=[
            *found.source_refs, "bd:x-5"])
    return issue


def _manual_run(tmp_path, project, monkeypatch, changes):
    """Materialize mit manuellem Worker und Review per Mock (CHANGES,
    PASS); die erste Review ändert den Stand einmal fremd. Hält im
    Korrekturzug, danach ändert der Worker den Ziel-Vorgang."""
    monkeypatch.setattr(map_start.cli, "read_issue", _with_source(
        map_start._written(tmp_path), tmp_path))
    # Die Quelle zählt hier für die Drift, nicht für die Auflösung.
    monkeypatch.setattr(
        assemble, "source_resolver", lambda *_: verbatim_sources
    )
    ref = map_start._refs(monkeypatch)
    start = PackageRunner.start

    def all_refs(runner, data, *args, **kwargs):
        for name in ("round_base", "reviewed_refs"):
            data[name] = dict(data["run_base"])
        return start(runner, data, *args, **kwargs)

    monkeypatch.setattr(PackageRunner, "start", all_refs)
    monkeypatch.setattr(
        beads_base, "build_beads_delta", _delta(changes))
    ask = MockAnswers.ask

    def review(agent, request):
        ref["n"] += ref["n"] == 1
        return ask(agent, request)

    monkeypatch.setattr(MockAnswers, "ask", review)
    path = map_start._materialize_profile(
        tmp_path, project, [map_start.FIX, map_start.PASS])
    path.write_text(path.read_text().replace(
        'executor = "mock"\nanswers = ["{}", "{}", "{}"]',
        'executor = "manual"',
    ))
    app = map_start.cli.commands(load_flow("materialize"),
                                 tmp_path / "f.toml")
    runs = ["--runs-dir", str(tmp_path / "runs")]
    store = RunStore(tmp_path / "runs", "planung")

    def invoke(*args):
        return CliRunner().invoke(app, [*args, *runs])

    invoke("start", "x-1", "--profile", str(path),
           "--run-id", "planung")
    ref["n"] += 1
    assert invoke("resume", "planung", "--answer", "{}").exit_code == 0
    assert store.load_record()["status"] == "awaiting_input"
    ref["n"] += 1
    return store, invoke


def test_manual_correction_ignores_foreign_change_outside_scope(
    tmp_path, project, monkeypatch
):
    """AC 12 manuell: fremde Änderung außerhalb der Lesemenge während
    der Review, danach der Korrekturzug ohne --accept-beads."""
    store, invoke = _manual_run(
        tmp_path, project, monkeypatch, {("r1", "r2"): ("x-9",)})
    result = invoke("resume", "planung", "--answer", "{}")
    assert result.exit_code == 0, result.output
    # Schreibzug der Phase cut.
    assert invoke("resume", "planung", "--answer", "{}").exit_code == 0
    record = store.load_record()
    assert record["status"] == "finished"
    assert record["data"]["beads_base"]["value"] == "r3"
    ignored = store.run_dir / "messages" / "beads-ignored-r2.json"
    assert '"issue_ids":["x-9"]' in ignored.read_text()


def test_manual_both_drifts_require_now(tmp_path, project, monkeypatch):
    """Fremd vor Zugbeginn und am Eltern-Vorgang im Zugfenster: verlangt
    wird nur der aktuelle Stand, eine Annahme genügt."""
    store, invoke = _manual_run(tmp_path, project, monkeypatch, {
        ("r1", "r2"): ("x-5",), ("r2", "r3"): ("x-0", "x-1"),
        ("r1", "r3"): ("x-0", "x-1", "x-5"),
    })
    data = store.load_record()["data"]
    assert data["task"]["beads_read_set"] == ["x-0", "x-1", "x-5"]
    assert data["run_base"]["beads"]["value"] == "r0"
    result = invoke("resume", "planung", "--answer", "{}")
    assert result.exit_code != 0
    assert "--accept-beads r3" in result.output
    result = invoke("resume", "planung", "--answer", "{}",
                    "--accept-beads", "r3")
    assert result.exit_code == 0, result.output
    # Schreibzug der Phase cut.
    assert invoke("resume", "planung", "--answer", "{}").exit_code == 0
    record = store.load_record()
    assert record["status"] == "finished"
    data = record["data"]
    for name in ("run_base", "round_base", "reviewed_refs"):
        assert data[name]["beads"]["value"] == "r3", name
    assert data["beads_base"]["value"] == "r3"
    assert sorted(data["changed_beads"]) == ["x-0", "x-1", "x-5"]


@pytest.mark.parametrize("fail_at", [1, 2])
def test_uncaptured_state_stops_run_failed(
    tmp_path, project, monkeypatch, fail_at
):
    """AC 9 im Lauf: Erfassung bei Zugbeginn (1) oder Zugende (2)."""
    monkeypatch.setattr(map_start.cli, "read_issue",
                        map_start._written(tmp_path))
    map_start._refs(monkeypatch)
    calls = []

    def capture(_repo):
        calls.append(1)
        if len(calls) == fail_at:
            raise DeltaCommandError("Dolt nicht erreichbar")
        return VcsRef(ChangeMedium.BEADS, "r0")

    monkeypatch.setattr(beads_base, "capture_beads_ref", capture)
    map_start._start_materialize(tmp_path, project, [map_start.PASS])
    record = RunStore(tmp_path / "runs", "planung").load_record()
    # Ereignis failed: der Halt heißt in run.toml stopped.
    assert (record["status"], record["state"]) == (
        "stopped", "materialize")
    assert record["halt_reason"].startswith(
        "RunStoreError: Beads-Stand nicht erfassbar: materialize")
