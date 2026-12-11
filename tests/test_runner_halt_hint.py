"""Halt-Fortsetzung trennt Freigabe und anschließende Antwort."""

import json
import shlex

import pytest
from typer.main import get_command

from ki_dev.flow.model import load_flow
from ki_dev.runner import cli
from ki_dev.runner.session_handoff import build_handoff
from tests.test_flow_package_external import (  # noqa: F401
    external_package,
    payload_package,
    run_payload,
)
from tests.test_flow_package_external import invoke as invoke_package
from tests.test_runner_cli_package import (
    invoke,
    profile,
    writing_mock,
)
from tests.test_runner_cli_package import (
    project as project_fixture,
)
from tests.test_runner_cli_resume import continued, start, store

CORRECT = (
    '{"event":"correct","decision_text":"Weiter mit Variante B"}'
)


@pytest.fixture
def project(tmp_path, monkeypatch):
    return project_fixture.__wrapped__(tmp_path, monkeypatch)


def verdict(event="fix", **extra):
    return {
        "event": event,
        "detail": "Test ergänzen" if event == "fix" else "",
        "requirement_ref": "AC1" if event == "fix" else None,
        "observations": [],
        "answers": dict.fromkeys(
            load_flow("implement").review_questions, "geprüft"
        ),
        **extra,
    }


@pytest.mark.parametrize(
    ("status", "command"),
    [
        ("stopped", "resume r7"),
        ("awaiting_input", "resume r7 --answer ANTWORT_JSON"),
        ("uncertain", "resume r7 --reconcile-result DATEI"),
        ("paused_interactive", "resume r7 --answer ANTWORT_JSON"),
        ("waiting", "resume r7 --answer ANTWORT_JSON"),
    ],
)
@pytest.mark.parametrize(
    "bead_data", [{}, {"bead_id": ""}, {"bead_id": "x-1"}],
    ids=["fehlend", "leer", "gesetzt"],
)
def test_handoff_names_halt_and_continuation(
    tmp_path, status, command, bead_data,
):
    note = build_handoff(
        store(tmp_path),
        flow="example",
        state="example.check",
        status=status,
        reason="Haltgrund",
        pending="op-00000042",
        data={"task": "privater Auftrag", **bead_data},
    )
    expected = {
        "run_id": "r7",
        "flow": "example",
        "state": "example.check",
        "status": status,
        "reason": "Haltgrund",
        "pending": "op-00000042",
        "next": f"ki-dev -f example {command}",
    }
    if status == "uncertain":
        # Ohne Änderung seit Aufrufbeginn auch ohne Ergebnisdatei.
        expected["next_unchanged"] = (
            "ki-dev -f example resume r7 --abandon-interrupted"
        )
    if bead_data.get("bead_id"):
        expected.update(bead_data)
    assert note == expected


@pytest.mark.parametrize("status", ["paused_interactive", "waiting"])
def test_halt_hint_uses_registered_command(tmp_path, status):
    flow = load_flow("implement")
    app = get_command(cli.commands(flow, tmp_path / "flow.toml"))
    note = build_handoff(
        store(tmp_path),
        flow=flow.name,
        state="implement.review",
        status=status,
        reason=None,
        pending=None,
        data={},
    )
    args = shlex.split(note["next"])
    command = app.commands[args[3]]
    with command.make_context(args[3], args[4:]) as context:
        assert context.params["run_id"] == "r7"
        assert context.params["answer"]


def pause(tmp_path, project, monkeypatch):
    writing_mock(monkeypatch)
    path = profile(tmp_path, project, review=[verdict()])
    path.write_text(
        path.read_text() + "\n[flow_limits]\nworker_attempts=1\n"
    )
    assert start(tmp_path, path)["status"] == "paused_interactive"


@pytest.mark.parametrize("status", ["paused_interactive", "waiting"])
def test_release_does_not_answer_following_question(
    tmp_path,
    project,
    monkeypatch,
    status,
):
    pause(tmp_path, project, monkeypatch)
    answer = '{"event":"answer"}'
    if status == "waiting":
        answer = json.dumps(verdict("PASS"))
        record = store(tmp_path).load_record()
        record["status"] = status
        record["machine"]["state"] = [
            status if s == "paused_interactive" else s
            for s in record["machine"]["state"]
        ]
        store(tmp_path).save_record(record)
    _, document = continued(tmp_path, "--answer", answer)
    assert document["status"] == "awaiting_input"
    assert document["state"] == "implement.decision"
    assert not any(
        e["event"] == "protocol_error"
        for e in store(tmp_path).load_events()
    )
    record = store(tmp_path).load_record()
    note = (
        store(tmp_path).run_dir
        / "handoffs"
        / (f"rev{record['revision']:06d}-awaiting_input.json")
    )
    schema = json.loads(note.read_text())["output_schema"]
    assert schema["properties"]["event"]["enum"] == [
        "accept",
        "approve",
        "correct",
        "source",
    ]
    _, document = continued(tmp_path, "--answer", CORRECT)
    assert document["status"] == "paused_interactive"
    assert store(tmp_path).load_record()["data"]["attempts"] == 2


@pytest.mark.parametrize(
    ("answer", "field"),
    [
        ('{"event":"PASS"}', "event"),
        ('{"event":7}', "event"),
        ('{"event":"accept","extra":true}', "extra"),
        ("[", "$"),
    ],
)
def test_invalid_decision_leaves_run_unchanged(
    tmp_path,
    project,
    monkeypatch,
    answer,
    field,
):
    pause(tmp_path, project, monkeypatch)
    continued(tmp_path, "--answer", '{"event":"answer"}')
    root = store(tmp_path).run_dir
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    result = invoke(tmp_path, "resume", "r7", "--answer", answer)
    assert result.exit_code == 2, result.output
    assert f"Antwort in implement.decision.{field}:" in result.output
    assert before == {
        p: p.read_bytes() for p in root.rglob("*") if p.is_file()
    }


@pytest.mark.parametrize(("payload", "path", "rule"), [
    ({"summary": "Probe"}, "count", "required"),
    ({"count": 3, "summary": False}, "summary", "type"),
    ({"count": 3, "summary": "Probe", "extra": True},
     "extra", "additionalProperties"),
])
def test_invalid_manual_turn_answer_leaves_run_unchanged(
    payload_package, tmp_path, capsys, payload, path, rule,  # noqa: F811
):
    flow = payload_package.read_text("utf-8")
    payload_package.write_text(
        flow.replace(', role = "reader"', ""), "utf-8",
    )
    result, run = run_payload(tmp_path, capsys, None)
    assert result["status"] == "awaiting_input"
    assert result["state"] == "read"
    before = run.record_path.read_bytes(), run.load_events()

    answer = json.dumps({"event": "answered", **payload})
    _, err = invoke_package(
        capsys, "-f", "payload", "resume", "payload",
        "--runs-dir", str(run.root), "--answer", answer, code=2,
    )
    assert f"Antwort in read.{path}: {rule}" in err
    assert "Probe" not in err
    assert (run.record_path.read_bytes(), run.load_events()) == before


@pytest.mark.parametrize(
    ("event", "control", "status"),
    [
        ("PASS", {}, "finished"),
        (
            "PASS",
            {"preflight_args": {}, "preflight_skip": {}},
            "finished",
        ),
        (
            "fix",
            {"preflight_args": {"profile-unit": "-v"}},
            "paused_interactive",
        ),
        (
            "fix",
            {"preflight_skip": {"profile-unit": "gezielt ausgelassen"}},
            "paused_interactive",
        ),
    ],
)
def test_manual_review_keeps_optional_map_control(
    tmp_path,
    project,
    monkeypatch,
    event,
    control,
    status,
):
    writing_mock(monkeypatch)
    path = profile(tmp_path, project)
    source = path.read_text().replace(
        '[review]\nexecutor = "mock"',
        '[review]\nexecutor = "inbox"',
    )
    begin = source.index("answers = ", source.index("[review]"))
    end = source.index("\n", begin)
    path.write_text(
        source[:begin]
        + source[end:]
        + "\n[flow_limits]\nworker_attempts=1\n"
    )
    document = start(tmp_path, path)
    assert document["state"] == "implement.review"
    assert document["status"] == "awaiting_input"
    _, document = continued(
        tmp_path, "--answer", json.dumps(verdict(event, **control))
    )
    assert document["status"] == status
    assert not any(
        e["event"] == "protocol_error"
        for e in store(tmp_path).load_events()
    )
