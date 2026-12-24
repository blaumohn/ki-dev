"""Paketeigene Felder und Kontextbausteine (ki-dev-ablauf-i7lf): ein
Ops-Modul weist ``PLUG`` aus; dessen Bausteine lesen die Laufdaten,
die eine vorige Op des Pakets zurückgab."""

import json

import pytest
from plumbum import local

from ki_dev.cli import main
from ki_dev.flow.model import FlowError, load_flow_file
from ki_dev.handoff.turn import PLUG, bind_flow, flow_plug, hand_over
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.context.blocks import state_turn
from ki_dev.ops.context.turn_input import TurnInput
from ki_dev.run_store import RunStore
from ki_dev.runner import cli

FLOW = '''\
name = "citations"
ops = "./citations"
templates = "citations"
start = "collect"
final = ["finished"]

[roles.reader]
beads = "none"
worktree = "read"

[vocabulary]
kinds = ["machine", "work", "final"]
events = ["collected", "done"]
operations = ["collect", "turn"]
context = ["quotes", "attempt"]

[op.collect]
do = "collect_quotes"
input = []
output = { quotes = ["quotes"] }
events = ["collected"]

[[state]]
id = "collect"
kind = "machine"
operation = [{ do = "collect" }]

[[state]]
id = "read"
kind = "work"
[[state.operation]]
do = "turn"
template = "read"
role = "reader"
context = [{ use = "quotes" }, { use = "attempt" }]
input = { quotes = "collect" }

[[state]]
id = "finished"
kind = "final"

[[transition]]
source = "collect"
event = "collected"
target = "read"

[[transition]]
source = "read"
event = "done"
target = "finished"
'''

OPS = '''\
"""Paket citations: eine Op sammelt Zitate, ein Baustein zeigt sie."""

from ki_dev.ops.context.blocks import BLOCKS, FIELDS
from ki_dev.runner.turns import Plug


def collect_quotes(ctx):
    text = (ctx.workdir / "quotes.txt").read_text(encoding="utf-8")
    return {"event": "collected", "quotes": text.splitlines()}


def _count(turn):
    return len(turn.data["quotes"])


def _quotes(turn):
    quotes = turn.data["quotes"]
    return ["", "Zitate:", *(f"> {quote}" for quote in quotes)]


PLUG = Plug({**FIELDS, "count": _count}, {**BLOCKS, "quotes": _quotes})
'''

TEMPLATE = "Auftrag ${bead}, ${count} Zitate\n"
QUOTES = "Erst denken.\nDann schreiben.\n"
ISSUE = BeadInput(id="x-1", title="Zitate", description="D")


@pytest.fixture
def package(tmp_path, monkeypatch):
    root = tmp_path / "pakete"
    (root / "templates" / "citations").mkdir(parents=True)
    (root / "citations.toml").write_text(FLOW, encoding="utf-8")
    (root / "citations.py").write_text(OPS, encoding="utf-8")
    (root / "templates" / "citations" / "read.txt").write_text(
        TEMPLATE, encoding="utf-8"
    )
    monkeypatch.setenv("KI_DEV_FLOW_PATH", str(root))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "read_issue", lambda *_: ISSUE)
    work = tmp_path / "work"
    work.mkdir()
    (work / "quotes.txt").write_text(QUOTES, encoding="utf-8")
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


def write_profile(tmp_path):
    work = tmp_path / "work"
    path = tmp_path / "mock.toml"
    path.write_text(
        f'workdir = {json.dumps(str(work))}\n'
        'access_profile = "read"\n'
        '[reader]\nexecutor = "mock"\n'
        f'answers = {json.dumps([json.dumps({"event": "done"})])}\n'
        '[finalization]\n'
        f'target_workdir = {json.dumps(str(work))}\n'
        'target_ref = "refs/heads/main"\ncommit_message = "Ergebnis"\n',
        encoding="utf-8",
    )
    return path


def start(capsys, tmp_path, code=0):
    runs = tmp_path / "runs"
    out, err = invoke(
        capsys, "-f", "citations", "start", "x-1",
        "--profile", str(write_profile(tmp_path)), "--run-id", "eins",
        "--runs-dir", str(runs), code=code,
    )
    return out, err, RunStore(runs, "eins")


def test_own_block_shows_run_data_of_the_previous_op(
    package, tmp_path, capsys,
):
    out, _, store = start(capsys, tmp_path)
    assert json.loads(out)["status"] == "finished"
    paths = sorted((store.run_dir / "handoffs" / "turns").glob("*.md"))
    [text] = [path.read_text(encoding="utf-8") for path in paths]
    assert text.startswith(
        "Auftrag x-1 - Zitate, 2 Zitate\n\nZitate:\n"
        "> Erst denken.\n> Dann schreiben.\n"
    )
    # Der Gerüstbaustein ``attempt`` steht weiter hinter dem eigenen.
    assert "Versuch:" in text.split("> Dann schreiben.\n", 1)[1]


def test_plug_of_the_ops_module_renders_own_field_and_block(package):
    flow = load_flow_file(package / "citations.toml")
    bind_flow(flow)
    subject = TurnInput(
        ISSUE, flow, "read", relay=True,
        subagents_locked=False, data={"quotes": ["Eins."]}
    )
    assert hand_over(flow, state_turn(flow, "read"), subject) == (
        "Auftrag x-1 - Zitate, 1 Zitate\n\nZitate:\n> Eins.\n"
    )


def test_module_without_plug_uses_the_framework(package):
    (package / "citations.py").write_text(
        OPS[:OPS.index("\n\ndef _count")] + "\n", encoding="utf-8"
    )
    flow = load_flow_file(package / "citations.toml")
    assert flow_plug(flow) is PLUG


def test_flow_without_ops_module_uses_the_framework(package):
    toml = FLOW.replace('ops = "./citations"\n', "")
    (package / "citations.toml").write_text(toml, encoding="utf-8")
    assert flow_plug(load_flow_file(package / "citations.toml")) is PLUG


def test_block_missing_from_framework_and_plug_fails_the_load(
    package, tmp_path, capsys,
):
    toml = FLOW.replace(
        'context = ["quotes", "attempt"]',
        'context = ["quotes", "attempt", "voice"]',
    )
    (package / "citations.toml").write_text(toml, encoding="utf-8")
    _, err, store = start(capsys, tmp_path, code=2)
    assert "citations.toml" in err
    assert "voice" in err
    assert not store.run_dir.exists()


def test_own_block_without_plug_fails_the_load(package):
    (package / "citations.py").write_text(
        OPS[:OPS.index("\n\ndef _count")] + "\n", encoding="utf-8"
    )
    flow = load_flow_file(package / "citations.toml")
    with pytest.raises(FlowError) as error:
        bind_flow(flow)
    assert "citations.toml" in str(error.value)
    assert "quotes" in str(error.value)


def test_plug_that_is_no_plug_is_a_load_error(package):
    ops = package / "citations.py"
    ops.write_text(
        OPS.replace("PLUG = Plug(", "PLUG = ("), encoding="utf-8"
    )
    flow = load_flow_file(package / "citations.toml")
    with pytest.raises(FlowError) as error:
        bind_flow(flow)
    assert "citations.toml" in str(error.value)
    assert str(ops) in str(error.value)



# --- Versuchszeile je Empfänger (ki-dev-ablauf-xnko) ------------------


@pytest.fixture
def implement_project(tmp_path, monkeypatch):
    from tests.test_runner_cli_package import project

    return project.__wrapped__(tmp_path, monkeypatch)


@pytest.fixture
def materialize_project(tmp_path, monkeypatch):
    from tests.test_materialize_rejection import project

    return project.__wrapped__(tmp_path, monkeypatch)


def _human_halt_text(run_dir):
    """Der Halt-Text an den Menschen unter ``inbox/``."""
    (path,) = (run_dir / "inbox").glob("*-human-*.input.md")
    return path.read_text(encoding="utf-8")


def _turns(run_dir, role):
    return [
        path.read_text(encoding="utf-8")
        for path in sorted((run_dir / "handoffs" / "turns").glob(
            f"*-{role}.md"
        ))
    ]


def test_implement_decision_tells_the_human_no_attempt(
    tmp_path, implement_project, monkeypatch,
):
    from tests.test_review_findings import _core
    from tests.test_runner_cli_package import profile
    from tests.test_runner_cli_resume import start, store
    from tests.test_runner_history_human import _agents, _continue

    _agents(monkeypatch, [{}, {}], [
        _core(event="decision", detail="AC2 widerspricht dem Test"),
        _core(),
    ])
    path = profile(tmp_path, implement_project)
    assert start(tmp_path, path)["state"] == "implement.decision"
    run_dir = store(tmp_path).run_dir
    halt = _human_halt_text(run_dir)
    assert "Empfänger: Mensch" in halt
    assert "attempt" not in halt
    assert "Versuch:" not in halt
    for role in ("worker", "review"):
        [prompt] = _turns(run_dir, role)
        assert "Versuch: r7:" in prompt
    answer = {"event": "correct", "decision_text": "AC2 gilt"}
    result = _continue(tmp_path, "--answer", json.dumps(answer))
    assert result["status"] == "finished"


def test_materialize_blocked_tells_the_human_no_attempt(
    tmp_path, materialize_project,
):
    from tests.test_materialize_rejection import _start

    answer = {"event": "blocked", "feedback": "bd: zu lang, teilen"}
    result = _start(tmp_path, materialize_project, [answer])
    assert json.loads(result.stdout)["state"] == "materialize.blocked"
    run_dir = tmp_path / "runs" / "planung"
    halt = _human_halt_text(run_dir)
    assert "| bd: zu lang, teilen" in halt
    assert "attempt" not in halt
    [write] = _turns(run_dir, "worker")
    assert "Versuch: planung:" in write


@pytest.mark.parametrize(("flow_name", "state", "shown"), [
    ("implement", "implement", True),
    ("implement", "implement.review", True),
    ("implement", "implement.decision", False),
    ("materialize", "materialize.blocked", False),
])
def test_relayed_role_keeps_attempt_line_human_does_not(
    flow_name, state, shown,
):
    """Ein Bote (``relay``) überbringt die Übergabe an eine Rolle; die
    Versuchszeile bleibt. Nur ein Zustand ohne Rolle geht an den
    Menschen."""
    from ki_dev.flow.model import load_flow
    from ki_dev.ops.context.blocks import BLOCKS

    subject = TurnInput(
        ISSUE, load_flow(flow_name), state, relay=True,
        subagents_locked=False, attempt="r:1",
    )
    lines = BLOCKS["attempt"](subject)
    assert bool(lines) is shown
    assert all(line.startswith("Versuch: r:1 ") for line in lines)


def test_only_a_turn_without_role_is_addressed_to_the_human(package):
    """Gemeinsame Regel (``ki_dev.flow.roles``): ein Zustand ohne
    Übergabe geht an niemanden, eine Übergabe mit Rolle an die Rolle."""
    from ki_dev.flow.model import load_flow
    from ki_dev.flow.roles import addressed_to_human, role_of

    flow = load_flow_file(package / "citations.toml")
    assert not addressed_to_human(flow, "collect")
    assert role_of(flow, "collect") is None
    assert not addressed_to_human(flow, "read")
    assert role_of(flow, "read") == "reader"
    implement = load_flow("implement")
    assert addressed_to_human(implement, "implement.decision")
