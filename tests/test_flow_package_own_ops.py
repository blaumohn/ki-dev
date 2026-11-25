"""Paket mit eigenem Python außerhalb des Gerüsts (ki-dev-ablauf-c8ki):
eigene Zustände ohne Muster, eigene Ops und eine Auftragsschleife,
in der die Rolle reader drei Aufträge nacheinander bearbeitet."""

import json
from pathlib import Path

import pytest
from plumbum import local

from ki_dev.cli import main
from ki_dev.flow.model import FlowError, load_flow_file
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.run_store import RunStore
from ki_dev.runner import cli
from ki_dev.runner.events import ABLAUF

FLOW = '''\
name = "zaehlen"
ops = "./zaehlen"
templates = "zaehlen"
start = "setup"
final = ["finished"]

[roles.reader]
beads = "none"
worktree = "read"

[vocabulary]
kinds = ["machine", "work", "final"]
events = ["prepared", "answered", "open", "done"]
operations = ["prepare", "turn", "advance"]
context = ["reading_hint"]

[op.prepare]
do = "count.prepare"
input = []
output = "tasks"
success = "prepared"

[op.advance]
do = "count.advance"
input = ["tasks", "values"]
output = "progress"
events = ["open", "done"]

[[state]]
id = "setup"
kind = "machine"
operation = [{ do = "prepare" }]

[[state]]
id = "read"
kind = "work"

[[state.operation]]
do = "turn"
template = "read"
role = "reader"
context = [{ use = "reading_hint" }]

[[state]]
id = "next_task"
kind = "machine"
operation = [{ do = "advance" }]

[[state]]
id = "finished"
kind = "final"

[[transition]]
source = "setup"
event = "prepared"
target = "read"

[[transition]]
source = "read"
event = "answered"
target = "next_task"

[[transition]]
source = "next_task"
event = "open"
target = "read"

[[transition]]
source = "next_task"
event = "done"
target = "finished"
'''

OPS = '''\
"""Ops des Pakets zaehlen: drei Aufträge, je eine Zahl als Antwort."""

import json
from dataclasses import dataclass, replace

from jsonschema import Draft202012Validator

from ki_dev.flow.binding import OperationSpec
from ki_dev.runner.cli import commands
from ki_dev.runner.limits import EMPTY_FLOW_SCHEMA
from ki_dev.runner.protocol import RunModel
from ki_dev.handoff.package import AnswerError

TASKS = ["Zähle die Äpfel.", "Zähle die Birnen.", "Zähle die Kirschen."]
ANSWER = {
    "type": "object", "required": ["wert"],
    "additionalProperties": False,
    "properties": {"wert": {"type": "integer"}},
}


@dataclass(frozen=True)
class CountOps:
    model = RunModel
    flow_limits = {}
    flow_limits_schema = EMPTY_FLOW_SCHEMA
    output_schemas = {"read": ANSWER}

    def catalog(self, _call):
        return {
            "count.prepare": OperationSpec(
                lambda: list(TASKS), {"maxItems": 0}, {"type": "array"},
            ),
            "count.advance": OperationSpec(
                _advance, {"type": "array"}, {"type": "object"},
            ),
        }

    def read(self, _call, handoff, raw):
        answer = json.loads(raw)
        if not Draft202012Validator(ANSWER).is_valid(answer):
            raise AnswerError(f"Antwort in {handoff.state} ungültig")
        values = [*handoff.data.get("values", []), answer["wert"]]
        return {"values": values}, "answered"

    def subject(self, base, data, _path):
        task = data["tasks"][len(data.get("values", []))]
        return replace(base, reading_hint=task)

    def review(self, _state):
        return False


def _advance(tasks, values):
    return {"event": "open" if len(values) < len(tasks) else "done"}


def package_ops(_flow):
    return CountOps()
'''

TEMPLATE = "Auftrag ${bead}\n"


TASKS = ("Zähle die Äpfel.", "Zähle die Birnen.", "Zähle die Kirschen.")
ANSWERS = [json.dumps({"wert": n}) for n in (1, 2, 3)]


@pytest.fixture
def package(tmp_path, monkeypatch):
    root = tmp_path / "pakete"
    (root / "templates" / "zaehlen").mkdir(parents=True)
    (root / "zaehlen").mkdir()
    (root / "zaehlen.toml").write_text(FLOW, encoding="utf-8")
    (root / "zaehlen" / "__init__.py").write_text(OPS, encoding="utf-8")
    (root / "templates" / "zaehlen" / "read.txt").write_text(
        TEMPLATE, encoding="utf-8"
    )
    monkeypatch.setenv("KI_DEV_FLOW_PATH", str(root))
    monkeypatch.chdir(tmp_path)
    issue = BeadInput(id="x-1", title="Zählen", description="D")
    monkeypatch.setattr(cli, "read_issue", lambda *_: issue)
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
    return root


def invoke(capsys, *args, code=0):
    with pytest.raises(SystemExit) as raised:
        main(list(args))
    out, err = capsys.readouterr()
    assert raised.value.code == code, (out, err)
    return out, err


def write_profile(tmp_path, answers):
    work = tmp_path / "work"
    path = tmp_path / "mock.toml"
    path.write_text(
        f'workdir = {json.dumps(str(work))}\n'
        'access_profile = "read"\n'
        '[reader]\nexecutor = "mock"\n'
        f'answers = {json.dumps(answers)}\n'
        '[finalization]\n'
        f'target_workdir = {json.dumps(str(work))}\n'
        'target_ref = "refs/heads/main"\ncommit_message = "Ergebnis"\n',
        encoding="utf-8",
    )
    return path


def start(capsys, tmp_path, profile, run_id):
    runs = tmp_path / "runs"
    out, _ = invoke(
        capsys, "-f", "zaehlen", "start", "x-1",
        "--profile", str(profile), "--run-id", run_id,
        "--runs-dir", str(runs),
    )
    return json.loads(out), RunStore(runs, run_id)


def handoffs(store):
    """Übergabetexte des Laufs in Operationsfolge (``op-NNNNNNNN-…``,
    fortlaufend nummeriert)."""
    paths = (store.run_dir / "handoffs" / "turns").glob("*.md")
    return [path.read_text(encoding="utf-8") for path in sorted(paths)]


def test_mock_run_finishes_with_three_answers_in_order(
    package, tmp_path, capsys,
):
    result, store = start(
        capsys, tmp_path, write_profile(tmp_path, ANSWERS), "eins"
    )
    assert result["status"] == "finished"
    assert result["state"] == "finished"
    assert store.load_record()["data"]["values"] == [1, 2, 3]
    texts = handoffs(store)
    assert len(texts) == 3
    for text, task in zip(texts, TASKS, strict=True):
        assert text.startswith("Auftrag x-1 - Zählen")
        assert task in text
        assert not set(TASKS) - {task} & {
            line.strip() for line in text.splitlines()
        }


def test_answer_violating_the_schema_is_a_protocol_error(
    package, tmp_path, capsys,
):
    bad = json.dumps({"wert": "eins"})
    result, store = start(
        capsys, tmp_path, write_profile(tmp_path, [bad, bad]), "drei"
    )
    assert result["status"] != "finished"
    assert result["state"] == "read"
    events = store.load_events()
    # Region des Laufs (alle außer ABLAUF), kein Ereignis des Ablaufs.
    assert [
        r["event"] for r in events if r["region"] != ABLAUF
    ].count("protocol_error") == 2
    assert not [
        r for r in events
        if r["region"] == ABLAUF and r["state"] == "read"
    ]
    assert "values" not in store.load_record()["data"]
    rejected = list((store.run_dir / "rejected").glob("*.json"))
    assert len(rejected) == 2


def test_package_without_package_ops_is_a_load_error(
    package, tmp_path, capsys,
):
    ops = package / "zaehlen" / "__init__.py"
    ops.write_text(
        "from ki_dev.runner.cli import commands  # noqa: F401\n",
        encoding="utf-8",
    )
    profile = write_profile(tmp_path, ANSWERS)
    args = ["start", "x-1", "--profile", str(profile)]
    _, err = invoke(capsys, "-f", "zaehlen", *args, code=2)
    line = next(
        line for line in err.splitlines() if "package_ops" in line
    )
    assert str(ops) in line


def test_documented_example_is_taken_from_the_package():
    doc = (
        Path(__file__).parents[1] / "docs" / "ablaufpakete.de.md"
    ).read_text(encoding="utf-8")
    example = OPS[OPS.index("    def read("):]
    assert f"```python\n{example}```" in doc
    assert len(example.splitlines()) <= 25


@pytest.mark.parametrize("params", ["{}", "{ cap = 3 }"])
def test_catalog_binding_params_are_a_load_error(package, params):
    path = package / "zaehlen.toml"
    path.write_text(FLOW.replace(
        "[op.advance]\n", f"[op.advance]\nparams = {params}\n",
    ), encoding="utf-8")
    message = r"zaehlen\.toml:.*op\.advance\.params"
    with pytest.raises(FlowError, match=message):
        load_flow_file(path)


def test_custom_catalog_cannot_silently_accept_params(
    package, tmp_path, capsys,
):
    path = package / "zaehlen.toml"
    path.write_text(FLOW.replace(
        'do = "count.advance"', 'do = "advance"\nparams = { cap = 3 }',
    ), encoding="utf-8")
    module = package / "zaehlen" / "__init__.py"
    module.write_text(OPS.replace('"count.advance":', '"advance":'),
                      encoding="utf-8")
    profile = write_profile(tmp_path, [])
    _, err = invoke(
        capsys, "-f", "zaehlen", "start", "x-1",
        "--profile", str(profile), code=2,
    )
    assert "zaehlen.toml: op.advance.params:" in err


def test_custom_package_ops_reject_declarative_answer_schema(
    package, tmp_path, capsys,
):
    path = package / "zaehlen.toml"
    path.write_text(FLOW.replace(
        'id = "read"\nkind = "work"\n',
        'id = "read"\nkind = "work"\nanswer_schema = {}\n',
    ), "utf-8")
    profile = write_profile(tmp_path, [])
    _, err = invoke(
        capsys, "-f", "zaehlen", "start", "x-1",
        "--profile", str(profile), code=2,
    )
    assert (
        "state.read.answer_schema: nur mit Standard-Paketvertrag" in err
    )


def test_resume_uses_start_params_after_profile_file_changes(
    package, tmp_path, capsys,
):
    (package / "zaehlen.toml").write_text(
        FLOW.replace('do = "count.prepare"', 'do = "prepare"')
        .replace('do = "count.advance"',
                 'do = "advance"\nparams = { cap = 3 }')
        .replace('input = ["tasks", "values"]', 'input = []')
        .replace('context = [{ use = "reading_hint" }]\n', ''),
        encoding="utf-8",
    )
    (package / "zaehlen" / "__init__.py").write_text(
        'def prepare(ctx):\n'
        '    return "prepared"\n'
        '\ndef advance(ctx):\n'
        '    return {"event": "done", "cap": ctx.params["cap"]}\n',
        encoding="utf-8",
    )
    profile = write_profile(tmp_path, [])
    profile_text = profile.read_text(encoding="utf-8").replace(
        'executor = "mock"\nanswers = []', 'executor = "inbox"',
    )
    profile_text += "[params.advance]\ncap = 5\n"
    profile.write_text(profile_text, encoding="utf-8")
    result, store = start(capsys, tmp_path, profile, "params")
    assert result["status"] == "awaiting_input"
    before = store.record_path.read_bytes()
    profile.write_text(profile_text.replace("cap = 5", "cap = 7"),
                       encoding="utf-8")
    resume = (
        "-f", "zaehlen", "resume", "params", "--runs-dir",
        str(store.root), "--answer", '{"event":"answered"}',
    )
    _, err = invoke(capsys, *resume, "--profile", str(profile), code=2)
    assert "params: anderer Lauf" in err
    assert store.record_path.read_bytes() == before
    out, _ = invoke(capsys, *resume)
    result = json.loads(out)
    assert result["status"] == "finished"
    assert result["params"] == {"advance": {"cap": 5}}
    assert store.load_record()["data"]["progress"]["cap"] == 5
