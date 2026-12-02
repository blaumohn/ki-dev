"""Untersuchung auf dem Review-Muster, ohne Schreibartefakt."""

import copy
import json
from pathlib import Path

import pytest
import typer
from typer.testing import CliRunner

from ki_dev.adapter.executors import Access
from ki_dev.adapter.mock import MockAnswers
from ki_dev.flow.model import (
    FlowError,
    load_flow,
    parse_flow,
    read_raw,
    with_pattern_catalog,
)
from ki_dev.flow.pattern_inputs import PatternError
from ki_dev.flow_ops import load_ops
from ki_dev.handoff import projection
from ki_dev.handoff.rendering import InputMissingError
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.git.finalizer import StaticFinalizer
from ki_dev.run_store import RunStore
from ki_dev.runner import cli
from tests.guideline_fixtures import (
    REPO,
    SOURCES,
    write_guideline_config,
)
from tests.handoff_fixtures import _preflight_project
from tests.turn_helpers import project_turn

RESULT = (
    "Belegt: evidence.txt:1. Vermutung: Ursache offen. "
    "Folge-Bead: Ursache prüfen."
).ljust(2000, "ä")
CORRECTED = (
    "Korrektur: evidence.txt:1 belegt nur den Zeitpunkt. "
    "Folge-Bead: Ursache prüfen."
).ljust(2000, "ä")
PASS = {"event": "PASS", "detail": "", "requirement_ref": None}


def write_guidelines(root):
    """Echte Quellen prüfen die Rollenanbindung des Pakets mit."""
    write_guideline_config(root)
    for source in SOURCES:
        target = root / source.path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((REPO / source.path).read_bytes())


@pytest.fixture
def project(tmp_path, monkeypatch):
    work = tmp_path / "work"
    work.mkdir()
    _preflight_project(work, checks="[]")
    write_guidelines(work)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        cli,
        "read_issue",
        lambda *_: BeadInput(
            id="x-1",
            title="Untersuchung",
            description="Frage",
            design="Lesen",
            acceptance_criteria="1. Ergebnis mit Fundstelle",
            source_refs=["evidence.txt:1"],
        ),
    )
    monkeypatch.setattr(cli, "_finalizer", lambda _: StaticFinalizer())
    return work


@pytest.mark.parametrize("correction", [False, True])
def test_mock_investigation_returns_result_to_review_and_finishes(
    tmp_path,
    project,
    monkeypatch,
    correction,
):
    answers = [json.dumps({"feedback": RESULT})]
    reviews = [PASS]
    if correction:
        answers.append(json.dumps({"feedback": CORRECTED}))
        reviews.insert(
            0,
            {
                "event": "fix",
                "detail": "Zeitpunkt präzisieren",
                "requirement_ref": "AC1",
            },
        )
    path = tmp_path / "investigation.toml"
    path.write_text(
        f"workdir = {json.dumps(str(project))}\n"
        'access_profile = "read"\n'
        '[worker]\nexecutor = "mock"\nanswers = '
        + json.dumps(answers, ensure_ascii=False)
        + "\n"
        '[review]\nexecutor = "mock"\nanswers = '
        + json.dumps([json.dumps(item) for item in reviews])
        + "\n"
        "[finalization]\n"
        f"target_workdir = {json.dumps(str(project))}\n"
        'target_ref = "HEAD"\ncommit_message = "Untersuchung"\n',
        encoding="utf-8",
    )
    requests = []
    original = MockAnswers.ask

    def ask(self, request):
        requests.append(request)
        return original(self, request)

    monkeypatch.setattr(MockAnswers, "ask", ask)
    before = set(project.rglob("*"))
    flow = load_flow("investigate")
    result = CliRunner().invoke(
        cli.commands(flow, tmp_path / "flow.toml"),
        [
            "start",
            "x-1",
            "--profile",
            str(path),
            "--run-id",
            "investigation",
            "--runs-dir",
            str(tmp_path / "runs"),
        ],
    )
    if result.exception:
        raise result.exception
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "finished"
    assert json.loads(result.stdout)["state"] == "finished"
    assert flow.ops == "ki_dev.runner.cli"
    assert not flow.bindings
    assert all(request.access is Access.READ for request in requests)
    assert RESULT in requests[1].prompt
    if correction:
        assert CORRECTED in requests[3].prompt
    record = RunStore(tmp_path / "runs", "investigation").load_record()
    assert (CORRECTED if correction else RESULT) in json.dumps(
        record, ensure_ascii=False
    )
    assert set(project.rglob("*")) == before


def test_correction_without_feedback_stops_before_review(
    tmp_path, project, monkeypatch
):
    reviews = [{
        "event": "fix", "detail": "Zeitpunkt präzisieren",
        "requirement_ref": "AC1",
    }]
    path = tmp_path / "investigation.toml"
    path.write_text(
        f"workdir = {json.dumps(str(project))}\n"
        'access_profile = "read"\n'
        '[worker]\nexecutor = "mock"\nanswers = '
        + json.dumps([json.dumps({"feedback": RESULT}), "{}"])
        + "\n"
        '[review]\nexecutor = "mock"\nanswers = '
        + json.dumps([json.dumps(item) for item in reviews])
        + "\n"
        "[finalization]\n"
        f"target_workdir = {json.dumps(str(project))}\n"
        'target_ref = "HEAD"\ncommit_message = "Untersuchung"\n',
        encoding="utf-8",
    )
    requests = []
    original = MockAnswers.ask

    def ask(self, request):
        requests.append(request)
        return original(self, request)

    monkeypatch.setattr(MockAnswers, "ask", ask)
    result = CliRunner().invoke(
        cli.commands(load_flow("investigate"), tmp_path / "flow.toml"),
        [
            "start", "x-1", "--profile", str(path),
            "--run-id", "investigation",
            "--runs-dir", str(tmp_path / "runs"),
        ],
    )
    if result.exception and result.exit_code != 1:
        raise result.exception
    output = result.stdout + result.stderr
    assert "braucht feedback (aus investigate.correction)" in output
    # Schreiben, erstes Review, Korrektur; kein zweites Review.
    assert len(requests) == 3


def test_correction_edge_declares_feedback_from_correction():
    flow = load_flow("investigate")
    (edge,) = [
        t for t in flow.outgoing("investigate.correction")
        if t.event == "done"
    ]
    assert edge.target == "investigate.review"
    assert edge.inputs == (("feedback", "investigate.correction"),)


def _with_again_input(**declaration):
    raw = copy.deepcopy(with_pattern_catalog(read_raw("investigate")))
    raw["phase"][0]["input"]["again"] = declaration
    return raw


def test_again_input_with_unknown_origin_is_rejected():
    with pytest.raises(FlowError, match="unbekannt nirgends") as error:
        parse_flow(_with_again_input(feedback="nirgends"))
    assert isinstance(error.value.__cause__, PatternError)


def test_again_input_with_edge_input_is_rejected():
    raw = _with_again_input(feedback="correction")
    pattern = raw["pattern"]["write_review"]
    (edge,) = [
        t for t in pattern["transition"]
        if t["source"] == "correction" and t["event"] == "done"
    ]
    edge["input"] = {"verdict": "review"}
    with pytest.raises(FlowError, match="again und input") as error:
        parse_flow(raw)
    assert isinstance(error.value.__cause__, PatternError)


def test_projection_passes_answer_to_review(tmp_path, monkeypatch):
    write_guidelines(tmp_path)
    issue = BeadInput(
        id="x-1",
        title="Untersuchung",
        description="Frage",
        design="Lesen",
        acceptance_criteria="1. Ergebnis mit Fundstelle",
        source_refs=["evidence.txt:1"],
    )
    monkeypatch.setattr(projection, "read_issue", lambda *_: issue)
    monkeypatch.chdir(tmp_path)
    answer = json.dumps({"feedback": RESULT})
    result = project_turn(
        "investigate", "investigate.review", (("investigate", answer),),
    )
    assert result.exit_code == 0, result.text
    assert "Reviewziel: investigate" in result.text
    assert RESULT in result.text


def test_projection_review_requires_investigation_answer(
    tmp_path, monkeypatch
):
    write_guidelines(tmp_path)
    issue = BeadInput(
        id="x-1",
        title="Untersuchung",
        description="Frage",
        design="Lesen",
        acceptance_criteria="1. Ergebnis mit Fundstelle",
        source_refs=["evidence.txt:1"],
    )
    monkeypatch.setattr(projection, "read_issue", lambda *_: issue)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(
        InputMissingError, match=r"braucht feedback \(aus investigate\)"
    ):
        project_turn("investigate", "investigate.review")


def test_projection_review_after_correction_requires_feedback(
    tmp_path, monkeypatch
):
    write_guidelines(tmp_path)
    issue = BeadInput(
        id="x-1",
        title="Untersuchung",
        description="Frage",
        design="Lesen",
        acceptance_criteria="1. Ergebnis mit Fundstelle",
        source_refs=["evidence.txt:1"],
    )
    monkeypatch.setattr(projection, "read_issue", lambda *_: issue)
    monkeypatch.chdir(tmp_path)
    answers = (
        ("investigate", json.dumps({"feedback": RESULT})),
        ("investigate.correction", "{}"),
    )
    with pytest.raises(
        InputMissingError,
        match=r"braucht feedback \(aus investigate\.correction\)",
    ):
        project_turn("investigate", "investigate.correction", answers)


def test_cli_offers_start_and_resume_like_implement():
    """``ki-dev -f investigate start`` (docs/ablauf-investigate.de.md):
    das Paket führt Läufe wie implement, nicht nur ``step``."""
    flow = load_flow("investigate")
    command = typer.main.get_command(load_ops(flow, Path("flow.toml")))
    assert {"start", "resume"} <= set(command.commands)
