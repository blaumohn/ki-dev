"""Grenze des Review-Befunds (detail) im gemeinsamen Review-Muster.

Beleg ebene-m5lnj5-3: ein Befund von 4005 Zeichen trug die
Korrekturübergabe von materialize über base_max_chars 5000. Die Grenze
steht im Antwortvertrag; passt der Befund nicht, urteilt der Reviewer
mit source oder decision über den Laufzuschnitt.
"""

import json

import pytest
from typer.testing import CliRunner

from ki_dev.adapter.mock import MockAnswers
from ki_dev.flow.model import load_flow, parse_flow, read_raw
from ki_dev.flow.review_flow import ReviewFlow
from ki_dev.flow.templates import text
from ki_dev.flow_ops.review.answers import ReviewOps
from ki_dev.handoff import assemble
from ki_dev.handoff.package import AnswerError, Call
from ki_dev.handoff.turn import hand_over
from ki_dev.handoff_limit import REPO_ORIGIN, BaseLimit
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.context.blocks import FIELDS, state_turn
from ki_dev.ops.context.turn_input import MissingTurnData, TurnInput
from ki_dev.ops.git.finalizer import StaticFinalizer
from ki_dev.review_decision import DEFAULT_REVIEW_DETAIL_MAX_CHARS
from ki_dev.run_store import RunStore
from ki_dev.runner import cli
from ki_dev.runner.handoff import Handoff
from tests.handoff_fixtures import _command, _preflight_project
from tests.source_helpers import verbatim_sources
from tests.test_flow_map_start import _add_cut_review

BASE = 5000
FLOWS = ("map", "graph", "materialize", "implement", "investigate")
OTHER_KINDS = ("write", "correction", "decision", "blocked")
ISSUE = BeadInput(
    id="x-1",
    title="Materialisierung eines groben Auftrags " * 4,
    description="Auftrag",
    design="Entwurf",
    acceptance_criteria="1. Kriterium\n2. [error] Fehlerfall",
    source_refs=["bd:t1qh"],
    model_tier="mittel",
)
INSTRUCTION = (
    "sonst source (zuerst Kartierung) oder decision (Teilung) mit "
    "kurzem Urteil zum Laufzuschnitt"
)


def _project(root, base=BASE):
    (root / "pyproject.toml").write_text(
        f"[tool.ki-dev.handoff]\nbase_max_chars = {base}\n"
    )


@pytest.fixture
def materialize(tmp_path, monkeypatch):
    _project(tmp_path)
    monkeypatch.chdir(tmp_path)
    return load_flow("materialize")


def _ops(flow):
    return ReviewOps(ReviewFlow(flow))


def _detail(length):
    return ("Befundtext-Q " * (length // 13 + 1))[:length]


def _answer(event, detail, ref=None):
    return json.dumps(
        {"event": event, "detail": detail, "requirement_ref": ref}
    )


def _read(flow, raw):
    handoff = Handoff("materialize.review", "a-1", {})
    return _ops(flow).read(Call(ISSUE), handoff, raw)


def _detail_max(flow):
    schema = _ops(flow).output_schemas["materialize.review"]
    return schema["properties"]["detail"]["maxLength"]


def test_default_limit_in_cli_schema(materialize):
    assert _detail_max(materialize) == DEFAULT_REVIEW_DETAIL_MAX_CHARS
    assert DEFAULT_REVIEW_DETAIL_MAX_CHARS == 2000


@pytest.mark.parametrize(
    "feedback, expected",
    [
        ({"review": 1500}, 1500),
        ({"review": 1500, "write": 3000}, 1500),
        ({"write": 3000}, DEFAULT_REVIEW_DETAIL_MAX_CHARS),
    ],
)
def test_phase_feedback_review_sets_the_limit(
    tmp_path, monkeypatch, feedback, expected
):
    _project(tmp_path)
    monkeypatch.chdir(tmp_path)
    raw = read_raw("materialize")
    raw["phase"][0]["feedback"] = feedback
    flow = parse_flow(raw)
    assert _detail_max(flow) == expected
    detail = _detail(expected)
    assert _read(flow, _answer("decision", detail))[1] == "decision"
    with pytest.raises(AnswerError, match=f"höchstens {expected} "):
        _read(flow, _answer("decision", detail + "x"))


def _transition(flow, source, event, target):
    (transition,) = [
        t
        for t in flow.outgoing(source)
        if t.event == event and t.target == target
    ]
    return transition


def _handoffs(flow):
    """Die Übergaben mit detail: Korrektur nach fix, Halt decision und
    Korrektur nach decision --correct-->."""
    review, decision = "materialize.review", "materialize.decision"
    correction = "materialize.correction"
    correct = _transition(flow, decision, "correct", correction)
    return [
        (
            "fix",
            correction,
            (_transition(flow, review, "fix", correction),),
            state_turn(flow, correction),
        ),
        (
            "decision",
            decision,
            (_transition(flow, review, "decision", decision),),
            state_turn(flow, decision),
        ),
        ("decision", correction, (correct,), correct.turn),
    ]


@pytest.mark.parametrize("index", range(3))
def test_detail_at_the_limit_fits_every_followup(materialize, index):
    event, state, path, turn = _handoffs(materialize)[index]
    detail = _detail(DEFAULT_REVIEW_DETAIL_MAX_CHARS)
    ref = "AC1" if event == "fix" else None
    update, chosen = _read(materialize, _answer(event, detail, ref))
    assert chosen == event
    subject = _ops(materialize).subject(
        TurnInput(
            ISSUE, materialize, state, relay=True,
            subagents_locked=False, attempt="a-2"
        ),
        update | {"decision_text": "Entscheidung"},
        path,
    )
    rendered = hand_over(
        materialize, turn, subject, BaseLimit(BASE, REPO_ORIGIN)
    )
    assert detail in rendered


def test_beleg_length_is_rejected_without_raw_text(materialize):
    with pytest.raises(AnswerError) as error:
        _read(materialize, _answer("fix", _detail(4005), "AC1"))
    message = str(error.value)
    assert "detail: höchstens 2000 Zeichen" in message
    assert "Laufzuschnitt" in message
    assert "Befundtext" not in message


def _run_materialize(tmp_path, monkeypatch, reviews):
    work = tmp_path / "work"
    work.mkdir()
    _preflight_project(work, checks=f"[{_command('noop', 'pass')}]")
    with (work / "pyproject.toml").open("a") as file:
        file.write(f"[tool.ki-dev.handoff]\nbase_max_chars = {BASE}\n")
    for root in (work, tmp_path):
        (root / ".ki-dev").mkdir()
        (root / ".ki-dev" / "config.toml").write_text(
            "[guidelines]\nsources = []\n"
        )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "read_issue", lambda *_: ISSUE)
    # Quellen ohne bd: der Test prüft die Grenze von detail.
    monkeypatch.setattr(
        assemble, "source_resolver", lambda *_: verbatim_sources
    )
    monkeypatch.setattr(cli, "_finalizer", lambda _: StaticFinalizer())
    profile = tmp_path / "materialize.toml"
    profile.write_text(
        f"workdir = {json.dumps(str(work))}\n"
        'access_profile = "read"\n'
        '[worker]\nexecutor = "mock"\nanswers = ["{}"]\n'
        '[review]\nexecutor = "mock"\nanswers = '
        + json.dumps(reviews)
        + "\n[finalization]\n"
        f"target_workdir = {json.dumps(str(work))}\n"
        'target_ref = "HEAD"\ncommit_message = "Zuschnitt"\n',
        encoding="utf-8",
    )
    _add_cut_review(profile)
    requests = []
    original = MockAnswers.ask

    def ask(self, request):
        requests.append((self, request))
        return original(self, request)

    monkeypatch.setattr(MockAnswers, "ask", ask)
    result = CliRunner().invoke(
        cli.commands(load_flow("materialize"), tmp_path / "flow.toml"),
        [
            "start", "x-1", "--profile", str(profile),
            "--run-id", "zuschnitt",
            "--runs-dir", str(tmp_path / "runs"),
        ],
    )
    assert result.exit_code == 0, result.output
    store = RunStore(tmp_path / "runs", "zuschnitt")
    return json.loads(result.stdout), requests, store.load_events()


def test_too_long_detail_retries_in_the_same_review_session(
    tmp_path, monkeypatch
):
    halt, requests, events = _run_materialize(
        tmp_path,
        monkeypatch,
        [
            _answer("fix", _detail(4005), "AC1"),
            _answer("source", "Zu grob geschnitten: zuerst kartieren"),
        ],
    )
    (error,) = [
        row
        for row in events
        if row["region"] == "operation"
        and row["event"] == "protocol_error"
    ]
    assert "detail: höchstens 2000 Zeichen" in error["reason"]
    assert "Befundtext" not in error["reason"]
    worker, first, retry = requests
    assert first[0] is retry[0] is not worker[0]
    detail = first[1].output_schema["properties"]["detail"]
    assert detail["maxLength"] == 2000
    # Keine Korrekturübergabe: der Umsetzer erhielt nur die erste.
    assert all(request is not worker[0] for request, _ in requests[1:])
    assert "HandoffBaseTooLongError" not in json.dumps(events)
    assert halt["state"] == "source"
    assert halt["status"] != "stopped"


@pytest.mark.parametrize("name", FLOWS)
def test_review_handoffs_name_limit_and_cut_instruction(
    tmp_path, monkeypatch, name
):
    monkeypatch.chdir(tmp_path)
    flow = load_flow(name)
    ops = _ops(flow)
    review_states = [
        state for state in flow.states if ops.review(state)
    ]
    assert review_states
    for state in review_states:
        subject = ops.subject(
            TurnInput(ISSUE, flow, state, relay=True,
            subagents_locked=False), {}, ()
        )
        answer = FIELDS["answer"](subject)
        assert "detail ≤ 2000 Zeichen, " in answer
        assert INSTRUCTION in answer
    for template in _review_templates(flow):
        assert "${answer}" in text(flow.templates, template, flow.root)


def _review_templates(flow):
    """Vorlagen, die eine Übergabe in einen Review-Zustand tragen:
    review am Zustand, again an der Kante aus der Korrektur (bei
    implement über den Vorlauf, Zustandsart machine)."""
    names = {
        state_turn(flow, state).template
        for state in flow.states
        if _kind(flow, state) == "review"
    }
    names |= {
        t.turn.template
        for t in flow.transitions
        if t.turn is not None
        and _kind(flow, t.source) == "correction"
        and _kind(flow, t.target) in ("review", "machine")
    }
    return names


def _kind(flow, state):
    return flow.state(state).kind


@pytest.mark.parametrize("name", FLOWS)
def test_other_handoffs_lack_the_instruction(
    tmp_path, monkeypatch, name
):
    monkeypatch.chdir(tmp_path)
    flow = load_flow(name)
    ops = _ops(flow)
    templates = {
        operation.turn.template
        for state in flow.states.values()
        if state.kind in OTHER_KINDS
        for operation in state.operations
        if operation.turn is not None
    } | {
        t.turn.template
        for t in flow.transitions
        if t.turn is not None and _kind(flow, t.target) in OTHER_KINDS
    }
    assert templates
    for template in templates:
        assert "${answer}" not in text(
            flow.templates, template, flow.root
        )
    for state in flow.states:
        if ops.review(state):
            continue
        subject = ops.subject(
            TurnInput(ISSUE, flow, state, relay=True,
            subagents_locked=False), {}, ()
        )
        with pytest.raises(MissingTurnData, match="detail_limit"):
            FIELDS["answer"](subject)
