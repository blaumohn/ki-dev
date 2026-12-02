"""Prüffragen je Turn: ``[phase.questions]`` wählt aus dem Katalog
``[review_question]`` (ki-dev-ablauf-2bgu.13).

Echte Klassen: ein Testablauf mit zwei ``write_review``-Phasen, die
Übergabe-Erzeugung und der Antwortvertrag; Ladefehler bis zum Start
mit Exit 2 ohne Laufverzeichnis."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest
from plumbum import local

import ki_dev.flow
from ki_dev.cli import main
from ki_dev.flow.model import FlowError, load_flow, load_flow_file
from ki_dev.flow.review_flow import ReviewFlow
from ki_dev.handoff.package import load_package_ops
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.review_decision import (
    ReviewContractError,
    cli_schema,
    parse_verdict,
)
from ki_dev.runner import cli
from tests.turn_helpers import render_handoff

FLOW_DIR = Path(ki_dev.flow.__file__).parent
LIMIT = 2000
ISSUE = BeadInput(
    id="x-1", title="Kurz", description="A", design="D",
    acceptance_criteria="1. [error] F", source_refs=["a.md#L1-L2"],
)
CATALOG = (
    '[review_question.q1]\ntext = "Frage eins?"\n'
    '[review_question.q2]\ntext = "Frage zwei?"\n'
)


def _blocks() -> tuple[str, str]:
    """Kopf und Phase von ``map.toml``; die Phase wird zweimal
    eingesetzt."""
    text = (FLOW_DIR / "map.toml").read_text(encoding="utf-8")
    head, marker, phase = text.partition("[[phase]]")
    renamed = head.replace('name = "map"', 'name = "qturns"')
    return renamed, marker + phase


def _flow_text(questions_a: str = "", questions_b: str = "") -> str:
    head, phase = _blocks()
    # review-implement trägt die Platzhalter der Prüffragen.
    phase = phase.replace("review-map", "review-implement")
    first = phase.replace('id = "map"', 'id = "a"').replace(
        'next = "finished"', 'next = "b"'
    )
    second = phase.replace('id = "map"', 'id = "b"')
    return "\n".join(
        [
            head.replace('start = "map"', 'start = "a"'),
            CATALOG,
            first,
            questions_a,
            second,
            questions_b,
        ]
    )


def _write(root: Path, text: str, name: str = "qturns") -> Path:
    """Ablaufdatei samt Vorlagensatz ``review`` unter ``root``."""
    (root / "templates").mkdir(parents=True)
    shutil.copytree(
        FLOW_DIR / "templates" / "review",
        root / "templates" / "review",
    )
    path = root / f"{name}.toml"
    path.write_text(text, encoding="utf-8")
    return path


FLAT_STATE = """
[[state]]
id = "side"
kind = "write"

[[state.operation]]
do = "turn"
template = "role-map"
role = "worker"
questions = ["q1"]

[[transition]]
source = ["side"]
event = "done"
target = "finished"

[[transition]]
source = "side"
event = "blocked"
target = "finished"
"""


def _selection(a: str, b: str) -> str:
    return _flow_text(
        f"[phase.questions]\nreview = {a}\n",
        f"[phase.questions]\nreview = {b}\n",
    )


@pytest.fixture
def chosen(tmp_path):
    return load_flow_file(
        _write(tmp_path / "pakete", _selection('["q1"]', '["q2"]'))
    )


def _handoff(flow, state):
    return render_handoff(
        ISSUE, state, flow=ReviewFlow(flow), relay=False
    )


def _answer(*questions: str) -> dict:
    return {
        "event": "PASS",
        "detail": "",
        "requirement_ref": None,
        "answers": dict.fromkeys(questions, "geprüft"),
        "observations": [],
    }


def test_each_handoff_names_only_the_questions_of_its_turn(chosen):
    first = _handoff(chosen, "a.review")
    second = _handoff(chosen, "b.review")
    assert "- q1: Frage eins?" in first
    assert "q2" not in first
    assert "- q2: Frage zwei?" in second
    assert "q1" not in second
    assert '"q1": "…"' in first
    assert '"q2": "…"' in second


def test_questions_follow_catalog_order_and_default_to_all(tmp_path):
    flow = load_flow_file(
        _write(tmp_path / "p", _selection('["q2", "q1"]', '["q2"]'))
    )
    assert list(flow.questions_for("a.review")) == ["q1", "q2"]
    assert list(flow.questions_for("b.review")) == ["q2"]
    # Ohne Auswahl gilt der ganze Katalog (ausdrücklicher Normalfall).
    assert list(flow.questions_for("a")) == ["q1", "q2"]


def test_answer_schema_requires_exactly_the_questions_of_the_turn(
    chosen,
):
    schemas = load_package_ops(chosen).output_schemas
    for state, expected in (("a.review", ["q1"]), ("b.review", ["q2"])):
        assert schemas[state] == cli_schema(chosen, LIMIT, state)
        answers = schemas[state]["properties"]["answers"]
        assert answers["required"] == expected
        assert list(answers["properties"]) == expected


def test_answer_with_the_question_of_another_turn_is_rejected(chosen):
    verdict = parse_verdict(
        _answer("q1"), chosen, detail_limit=LIMIT, state="a.review"
    )
    assert set(verdict.answers) == {"q1"}
    for answer, message in (
        (_answer("q2"), "answers.q1: fehlt"),
        (_answer("q1", "q2"), "answers.q2: unbekanntes Feld"),
    ):
        with pytest.raises(ReviewContractError, match=message):
            parse_verdict(
                answer, chosen, detail_limit=LIMIT, state="a.review"
            )
    with pytest.raises(ReviewContractError, match="answers.q2: fehlt"):
        parse_verdict(
            _answer("q1"), chosen, detail_limit=LIMIT, state="b.review"
        )


def test_unchosen_flow_keeps_all_questions_everywhere(tmp_path):
    flow = load_flow_file(
        _write(tmp_path / "p", _flow_text())
    )
    schemas = load_package_ops(flow).output_schemas
    for state in ("a.review", "b.review"):
        answers = schemas[state]["properties"]["answers"]
        assert answers["required"] == ["q1", "q2"]


def _unknown_turn(tmp_path):
    return _write(
        tmp_path / "p",
        _flow_text('[phase.questions]\nreveiw = ["q1"]\n'),
    )


def _unknown_id(tmp_path):
    return _write(
        tmp_path / "p",
        _flow_text('[phase.questions]\nreview = ["q9"]\n'),
    )


def _write_turn(tmp_path):
    return _write(
        tmp_path / "p",
        _flow_text('[phase.questions]\nwrite = ["q1"]\n'),
    )


def _correction_turn(tmp_path):
    return _write(
        tmp_path / "p",
        _flow_text('[phase.questions]\ncorrection = ["q1"]\n'),
    )


def _flat_state(tmp_path):
    """Flacher Zustand ohne Review-Antwort mit Auswahl an seiner
    Übergabe."""
    return _write(
        tmp_path / "p",
        _flow_text()
        + FLAT_STATE,
    )


LOAD_ERRORS = [
    (_unknown_turn, ["questions.reveiw: unbekannt"]),
    (_unknown_id, ["questions.0", "q9"]),
]
PACKAGE_ERRORS = [
    (_write_turn, ["a.write: questions"]),
    (_correction_turn, ["a.correction: questions"]),
    (_flat_state, ["side", "questions"]),
]


@pytest.mark.parametrize(("build", "parts"), LOAD_ERRORS)
def test_bad_selection_fails_loading_with_field_path(
    tmp_path, build, parts
):
    with pytest.raises(FlowError) as raised:
        load_flow_file(build(tmp_path))
    for part in parts:
        assert part in str(raised.value)


@pytest.mark.parametrize(("build", "parts"), PACKAGE_ERRORS)
def test_selection_on_a_turn_without_review_answer_fails(
    tmp_path, build, parts
):
    path = build(tmp_path)
    flow = load_flow_file(path)
    with pytest.raises(FlowError) as raised:
        load_package_ops(flow)
    for part in parts:
        assert part in str(raised.value)
    assert "beantwortet keine Prüffragen" in str(raised.value)


def _workdir(tmp_path: Path) -> Path:
    work = tmp_path / "work"
    work.mkdir()
    with local.cwd(work):
        for args in (
            ("init", "-q"),
            ("config", "user.name", "test"),
            ("config", "user.email", "test@example.invalid"),
            ("commit", "--allow-empty", "-qm", "Basis"),
        ):
            local["git"][args].run(retcode=0, timeout=10)
    return work


def _profile(tmp_path: Path, work: Path) -> Path:
    path = tmp_path / "mock.toml"
    path.write_text(
        f'workdir = "{work}"\naccess_profile = "read"\n'
        '[worker]\nexecutor = "mock"\nanswers = []\n'
        '[review]\nexecutor = "mock"\nanswers = []\n'
        f'[finalization]\ntarget_workdir = "{work}"\n'
        'target_ref = "refs/heads/main"\ncommit_message = "E"\n',
        encoding="utf-8",
    )
    return path


@pytest.mark.parametrize(
    ("build", "parts"), LOAD_ERRORS + PACKAGE_ERRORS
)
def test_start_aborts_with_exit_2_before_any_run(
    tmp_path, monkeypatch, capsys, build, parts
):
    path = build(tmp_path)
    runs = tmp_path / "runs"
    profile = _profile(tmp_path, _workdir(tmp_path))
    monkeypatch.setenv("KI_DEV_FLOW_PATH", str(path.parent))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "read_issue", lambda *_: ISSUE)
    with pytest.raises(SystemExit) as raised:
        main([
            "-f", path.stem, "start", "x-1", "--profile", str(profile),
            "--runs-dir", str(runs),
        ])
    assert raised.value.code == 2
    message = re.sub(r"\s+", " ", capsys.readouterr().err)
    assert "Ablauffehler:" in message
    for part in parts:
        assert part in message
    assert not runs.exists()


def test_catalog_key_with_hyphen_is_rejected_with_field_path(tmp_path):
    text = _flow_text().replace(
        "[review_question.q2]", "[review_question.q-2]"
    )
    with pytest.raises(FlowError, match="review_question: pattern"):
        load_flow_file(_write(tmp_path / "p", text))


def test_shipped_flows_declare_no_selection():
    for name in ("implement", "map", "graph", "materialize"):
        flow = load_flow(name)
        assert all(
            op.questions is None
            for state in flow.states.values()
            for op in state.operations
        )
