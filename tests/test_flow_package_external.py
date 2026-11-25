"""Externe Parameterpakete über KI_DEV_FLOW_PATH und die CLI."""

import json
from pathlib import Path

import pytest
from plumbum import local

from ki_dev.cli import main
from ki_dev.flow.model import FlowError, load_flow_file
from ki_dev.flow.templates import text
from ki_dev.handoff import projection
from ki_dev.handoff.package import load_package_ops
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.git.finalizer import StaticFinalizer
from ki_dev.run_store import RunStore
from ki_dev.runner import cli
from ki_dev.runner.events import ABLAUF
from ki_dev.runner.limits import RUN_DEFAULTS
from tests.turn_helpers import project_turn

FLOW = '''\
name = "implement"
ops = "ki_dev.runner.cli"
templates = "external"
pattern_catalog = ["ki_dev:review"]
start = "implement"

[roles.worker]
beads = "none"
worktree = "write"

[roles.review]
beads = "none"
worktree = "read"

[[phase]]
id = "implement"
use = "write_review"
next = "finished"

[phase.template]
write = "write"
review = "review"
again = "review"

[phase.role]
write = "worker"
review = "review"
correction = "worker"
'''

TEMPLATES = {
    "write": "Paketvorlage außerhalb des Gerüsts: ${bead}\n\n"
             "${answer_done}\n",
    "review": "Paketprüfung: ${bead}\n\n${answer}\n",
    "decision-other": "Entscheidung: ${bead}\n",
    "write-again": "Schreiben fortsetzen: ${bead}\n\n"
                   "${answer_done}\n",
    "write-decision": "Schreibblockade: ${bead}\n",
    "decision-changes": "Korrektur: ${bead}\n\n${answer_done}\n",
}


@pytest.fixture
def external_package(tmp_path, monkeypatch):
    root = tmp_path / "pakete"
    templates = root / "templates" / "external"
    templates.mkdir(parents=True)
    (root / "implement.toml").write_text(FLOW, encoding="utf-8")
    for name, content in TEMPLATES.items():
        (templates / f"{name}.txt").write_text(
            content, encoding="utf-8"
        )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("KI_DEV_FLOW_PATH", str(root))
    issue = BeadInput(
        id="x-1", title="Auftrag", description="Beschreibung",
        design="Entwurf", acceptance_criteria="1. Ergebnis",
    )
    monkeypatch.setattr(projection, "read_issue", lambda *_: issue)
    monkeypatch.setattr(cli, "read_issue", lambda *_: issue)
    return root


def invoke(capsys, *args, code=0):
    with pytest.raises(SystemExit) as raised:
        main(list(args))
    out, err = capsys.readouterr()
    assert raised.value.code == code, (out, err)
    return out, err


def test_projection_uses_external_template_and_answer_format(
    external_package,
):
    out = project_turn("implement", "implement").text
    assert out.startswith("Paketvorlage außerhalb des Gerüsts: x-1")
    assert out.rstrip().endswith(text("turns", "answer-done"))


def test_mock_run_finishes_with_the_external_package(
    external_package, tmp_path, monkeypatch, capsys,
):
    work = init_workdir(tmp_path)
    monkeypatch.setattr(cli, "_finalizer", lambda _: StaticFinalizer())
    profile = tmp_path / "mock.toml"
    profile.write_text(
        f'workdir = {json.dumps(str(work))}\n'
        'access_profile = "write"\n'
        '[worker]\nexecutor = "mock"\nanswers = [\'{}\']\n'
        '[review]\nexecutor = "mock"\n'
        'answers = [\'{"event":"PASS","detail":"",'
        '"requirement_ref":null}\']\n'
        '[finalization]\n'
        f'target_workdir = {json.dumps(str(work))}\n'
        'target_ref = "HEAD"\ncommit_message = "Ergebnis"\n',
        encoding="utf-8",
    )
    runs = tmp_path / "runs"
    out, err = invoke(
        capsys, "-f", "implement", "start", "x-1",
        "--profile", str(profile), "--run-id", "external",
        "--runs-dir", str(runs),
    )
    assert str(external_package / "implement.toml") in err
    result = json.loads(out)
    assert result["status"] == "finished"
    assert result["state"] == "finished"
    turns = RunStore(runs, "external").run_dir / "handoffs" / "turns"
    assert any(
        path.read_text(encoding="utf-8").startswith(
            "Paketvorlage außerhalb des Gerüsts: x-1"
        ) for path in turns.glob("*.md")
    )


def test_missing_external_flow_is_reported(
    external_package, capsys,
):
    path = external_package / "external_only.toml"
    path.write_text(
        FLOW.replace('name = "implement"', 'name = "external_only"'),
        encoding="utf-8",
    )
    out = project_turn("external_only", "implement").text
    assert out.startswith("Paketvorlage außerhalb des Gerüsts: x-1")
    # Der eigene Name existiert nur im Paket, nie im Gerüst.
    path.unlink()
    (external_package / "implement.toml").unlink()
    out, err = invoke(
        capsys, "-f", "external_only", "start", "x-1", code=2,
    )
    assert not out
    assert "Ablauf external_only nicht gefunden" in err
    assert str(path) in err


def test_documented_package_matches_the_fixture():
    doc = (
        Path(__file__).parents[1] / "docs" / "ablaufpakete.de.md"
    ).read_text(encoding="utf-8")
    assert f"```toml\n{FLOW}```" in doc
    for name, content in TEMPLATES.items():
        assert f"`templates/external/{name}.txt`" in doc
        assert f"```text\n{content}```" in doc


PAYLOAD_FLOW = '''\
name = "payload"
ops = "./payload"
start = "read"
final = ["finished"]

[roles.reader]
beads = "none"
worktree = "read"

[vocabulary]
kinds = ["work", "machine", "final"]
events = ["answered", "saved"]
operations = ["turn", "save"]

[op.save]
do = "save"
input = ["summary", "count"]
output = "saved"
success = "saved"
params = { prefix = "Ergebnis" }

[[state]]
id = "read"
kind = "work"
operation = [{ do = "turn", template = "read", role = "reader" }]

[state.answer_schema]
required = ["summary", "count"]

[state.answer_schema.properties]
summary = { type = "string", minLength = 1 }
count = { type = "integer", minimum = 0 }

[[state]]
id = "save"
kind = "machine"
operation = [{ do = "save" }]

[[state]]
id = "finished"
kind = "final"

[[transition]]
source = "read"
event = "answered"
target = "save"

[[transition]]
source = "save"
event = "saved"
target = "finished"
'''


@pytest.fixture
def payload_package(external_package):
    root = external_package
    templates = root / "templates" / "payload"
    templates.mkdir()
    (templates / "read.txt").write_text("Lies: ${bead}\n", "utf-8")
    (root / "payload.py").write_text(
        "def save(ctx):\n"
        "    return {\"inputs\": ctx.inputs, \"params\": ctx.params}\n",
        "utf-8",
    )
    path = root / "payload.toml"
    path.write_text(PAYLOAD_FLOW, "utf-8")
    return path


def init_workdir(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    with local.cwd(work):
        for args in (
            ("init", "-q", "-b", "main"),
            ("config", "user.name", "test"),
            ("config", "user.email", "test@example.invalid"),
            ("commit", "--allow-empty", "-qm", "Basis"),
        ):
            local["git"][args].run(retcode=0, timeout=10)
    return work


def run_payload(tmp_path, capsys, answers, *, pattern=False):
    work = init_workdir(tmp_path)
    profile = tmp_path / "mock.toml"
    review_profile = (
        '[worker]\nexecutor = "mock"\nanswers = [\'{}\']\n'
        '[review]\nexecutor = "mock"\n'
        'answers = [\'{"event":"PASS","detail":"",'
        '"requirement_ref":null}\']\n'
    ) if pattern else ""
    reader_profile = (
        '[reader]\nexecutor = "mock"\n'
        f'answers = {json.dumps(answers)}\n'
    ) if answers is not None else ""
    access = "write" if pattern else "read"
    profile.write_text(
        f'workdir = {json.dumps(str(work))}\n'
        f'access_profile = "{access}"\n'
        f'{reader_profile}{review_profile}'
        '[params.save]\nprefix = "Probe"\n'
        '[finalization]\n'
        f'target_workdir = {json.dumps(str(work))}\n'
        'target_ref = "refs/heads/main"\ncommit_message = "Ergebnis"\n',
        "utf-8",
    )
    runs = tmp_path / "runs"
    out, _ = invoke(
        capsys, "-f", "payload", "start", "x-1", "--profile",
        str(profile), "--run-id", "payload", "--runs-dir", str(runs),
    )
    return json.loads(out), RunStore(runs, "payload")


VALID_ANSWER = '{"event":"answered","summary":"Drei Funde","count":3}'


@pytest.mark.parametrize(
    "pattern", [False, True], ids=["own", "pattern"],
)
def test_turn_fields_reach_a_package_function(
    payload_package, tmp_path, capsys, monkeypatch, pattern,
):
    if pattern:
        use_review_pattern(payload_package)
        monkeypatch.setattr(
            cli, "_finalizer", lambda _: StaticFinalizer(),
        )
    ops = load_package_ops(load_flow_file(payload_package))
    assert set(ops.output_schemas["read"]["required"]) == {
        "event", "summary", "count",
    }
    result, store = run_payload(
        tmp_path, capsys, [VALID_ANSWER], pattern=pattern,
    )
    assert result["status"] == "finished"
    data = store.load_record()["data"]
    assert data["saved"] == {
        "inputs": {"summary": "Drei Funde", "count": 3},
        "params": {"prefix": "Probe"},
    }
    assert "event" not in data


def use_review_pattern(path):
    review = (
        FLOW.replace('name = "implement"', 'name = "payload"')
        .replace('ops = "ki_dev.runner.cli"', 'ops = "./payload"')
        .replace('next = "finished"', 'next = "read"')
    )
    own_states = PAYLOAD_FLOW[PAYLOAD_FLOW.index("[roles.reader]"):]
    own_states = (
        own_states.replace('"machine", "final"', '"machine"')
        .replace('"turn", "save"', '"save"')
        .replace('[[state]]\nid = "finished"\nkind = "final"\n\n', '')
    )
    path.write_text(review + "\n" + own_states, "utf-8")
    (path.parent / "templates" / "external" / "read.txt").write_text(
        "Lies: ${bead}\n", "utf-8",
    )


@pytest.mark.parametrize(("answer", "field"), [
    ('{"event":"answered","summary":"Drei Funde"}', "count"),
    ('{"event":"answered","summary":true,"count":3}', "summary"),
    (VALID_ANSWER.replace("answered", "vertraulich"), "event"),
    (VALID_ANSWER[:-1] + ',"extra":"vertraulich"}', "extra"),
])
def test_bad_turn_fields_are_reported_to_the_next_attempt(
    payload_package, tmp_path, capsys, answer, field,
):
    limit = RUN_DEFAULTS["protocol_attempts"]
    result, store = run_payload(
        tmp_path, capsys, [answer] * limit + [VALID_ANSWER],
    )
    assert result["status"] == "stopped"
    assert result["state"] == "read"
    assert f"Protokollfehler ({limit}/{limit})" in result["reason"]
    assert f"Antwort in read.{field}:" in result["reason"]
    assert "vertraulich" not in result["reason"]
    data = store.load_record()["data"]
    assert not {"summary", "count", "saved"} & data.keys()
    events = store.load_events()
    assert sum(
        row["event"] == "protocol_error"
        and row["region"] == "operation"
        for row in events
    ) == limit
    assert not any(row["region"] == ABLAUF for row in events)
    turns = store.run_dir / "handoffs" / "turns"
    (first,) = turns.glob("*-reader.md")
    (retry,) = turns.glob("*-reader-2.md")
    assert "Protokollfehler" not in first.read_text("utf-8")
    prompt = retry.read_text("utf-8")
    assert f"Antwort in read.{field}:" in prompt
    assert "vertraulich" not in prompt


def test_invalid_turn_schema_is_a_load_error(payload_package):
    payload_package.write_text(PAYLOAD_FLOW.replace(
        'type = "integer"', 'type = "vertraulich"'
    ), "utf-8")
    with pytest.raises(FlowError) as raised:
        load_flow_file(payload_package)
    assert "state.read.answer_schema.properties.count.type" in str(
        raised.value
    )
    assert "vertraulich" not in str(raised.value)


def test_answer_schema_outside_a_turn_is_a_load_error(payload_package):
    payload_package.write_text(PAYLOAD_FLOW.replace(
        'operation = [{ do = "save" }]\n',
        'operation = [{ do = "save" }]\nanswer_schema = {}\n',
    ), "utf-8")
    with pytest.raises(FlowError, match=(
        r"state\.save\.answer_schema: nur für Turn-Zustände"
    )):
        load_flow_file(payload_package)
