"""Start prüft die für checks.recheck benötigte Profiltabelle."""

import json
import sys
import tomllib
from dataclasses import replace

from ki_dev.flow.binding import Binding
from ki_dev.flow.model import Operation, load_flow, parse_flow
from ki_dev.handoff.turn import MISSING_RECHECK, PROFILE_REMEDY
from ki_dev.ops.checks.recheck import recheck_spec
from ki_dev.runner import cli
from tests import test_runner_cli_package as base
from tests.test_package_projection import _FLOW, DraftOps

project = base.project


def _flow():
    flow = load_flow("implement")
    bindings = dict(flow.bindings)
    bindings["other_name"] = Binding(
        "checks.recheck",
        (),
        {"wrong": ["wrong"]},
        events=("ok", "wrong"),
    )
    states = dict(flow.states)
    final = states["finished"]
    states["finished"] = replace(
        final,
        operations=(*final.operations, Operation(do="other_name")),
    )
    return replace(flow, bindings=bindings, states=states)


def _invoke(tmp_path, flow, *args):
    return base.runner.invoke(
        cli.commands(flow, tmp_path / "flow.toml"),
        [*args, "--runs-dir", str(tmp_path / "runs")],
    )


def test_missing_table_stops_before_agent_and_resume_stops_again(
    tmp_path,
    project,
    monkeypatch,
):
    calls = base.writing_mock(monkeypatch)
    path = base.profile(tmp_path, project)
    flow = _flow()
    result = _invoke(
        tmp_path,
        flow,
        "start",
        "x-1",
        "--profile",
        str(path),
        "--run-id",
        "r1",
    )
    assert result.exit_code == 2, (result.output, result.exception)
    document = json.loads(result.stdout)
    assert document["status"] == "stopped", result.output
    assert "checks.recheck" in document["reason"]
    assert "[recheck]" in document["reason"]
    assert not calls
    for reason in (document["reason"], _resumed(tmp_path, flow)):
        assert reason.endswith(
            f"{MISSING_RECHECK}; {PROFILE_REMEDY}"
        ), reason
    assert not calls


def _resumed(tmp_path, flow):
    result = _invoke(tmp_path, flow, "resume", "r1")
    assert result.exit_code == 2, (result.output, result.exception)
    document = json.loads(result.stdout)
    assert document["status"] == "stopped"
    return document["reason"]


def test_valid_table_allows_start(tmp_path, project, monkeypatch):
    calls = base.writing_mock(monkeypatch)
    path = base.profile(tmp_path, project)
    with path.open("a") as profile:
        profile.write(
            f'\n[recheck]\nargv = [{json.dumps(sys.executable)}, '+
            '"-c", "pass"]\n'
        )
    result = _invoke(
        tmp_path,
        _flow(),
        "start",
        "x-1",
        "--profile",
        str(path),
        "--run-id",
        "r2",
    )
    assert result.exit_code == 0, (result.output, result.exception)
    assert json.loads(result.stdout)["status"] == "finished", (
        result.output
    )
    assert calls


def test_flow_without_recheck_starts_without_table(
    tmp_path, project, monkeypatch
):
    calls = base.writing_mock(monkeypatch)
    path = base.profile(tmp_path, project)
    result = _invoke(
        tmp_path,
        load_flow("implement"),
        "start",
        "x-1",
        "--profile",
        str(path),
        "--run-id",
        "r3",
    )
    assert result.exit_code == 0, (result.output, result.exception)
    assert json.loads(result.stdout)["status"] == "finished", (
        result.output
    )
    assert calls


def test_missing_check_entry_and_recheck_are_both_reported(
    tmp_path, project, monkeypatch,
):
    from tests.test_criteria_checks_start import _issue

    calls = base.writing_mock(monkeypatch)
    _issue(monkeypatch, "`sh -n missing.sh` ist grün", "[error] Fehler")
    path = base.profile(tmp_path, project)
    result = _invoke(
        tmp_path, _flow(), "start", "x-1", "--profile", str(path),
        "--run-id", "r4",
    )
    assert result.exit_code == 2, (result.output, result.exception)
    document = json.loads(result.stdout)
    assert document["status"] == "stopped"
    assert "sh -n missing.sh" in document["reason"]
    assert "checks.recheck" in document["reason"]
    assert "[recheck]" in document["reason"]
    assert document["reason"].count(PROFILE_REMEDY) == 1
    assert not calls


def test_recheck_identified_by_do_without_preflight(
    tmp_path, project, monkeypatch,
):
    raw = tomllib.loads(_FLOW)
    raw["vocabulary"]["kinds"].append("machine")
    raw["vocabulary"]["events"].extend(["ok", "wrong"])
    raw["vocabulary"]["operations"].append("other_name")
    raw["op"] = {"other_name": {
        "do": "checks.recheck", "input": [],
        "output": {"wrong": ["wrong"]}, "events": ["ok", "wrong"],
    }}
    raw["state"].append({
        "id": "recheck", "kind": "machine",
        "operation": [{"do": "other_name"}],
    })
    raw["transition"][0]["target"] = "recheck"
    raw["transition"].extend(
        {"source": "recheck", "event": event, "target": "summary"}
        for event in ("ok", "wrong")
    )
    flow = parse_flow(raw)
    flow = replace(flow, root=load_flow("implement").root)
    monkeypatch.setattr(
        DraftOps, "catalog", lambda _self, call: {
            "checks.recheck": recheck_spec(call.recheck),
        },
    )
    calls = base.writing_mock(monkeypatch)
    path = base.profile(tmp_path, project)
    source = path.read_text()
    start = source.index("[review]\n")
    end = source.index("\n[", start)
    path.write_text(source[:start] + source[end + 1:])
    with path.open("a") as profile:
        profile.write(
            '\n[writer]\nexecutor="mock"\n'
            '[checker]\nexecutor="mock"\n'
        )
    result = _invoke(
        tmp_path, flow, "start", "x-1", "--profile", str(path),
        "--run-id", "r5",
    )
    assert result.exit_code == 2, (result.output, result.exception)
    document = json.loads(result.stdout)
    assert document["status"] == "stopped"
    assert "checks.recheck" in document["reason"]
    assert "[recheck]" in document["reason"]
    assert not calls
