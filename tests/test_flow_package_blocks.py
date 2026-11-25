"""Paketeigene Felder und Kontextbausteine (ki-dev-ablauf-i7lf): ein
Ops-Modul weist ``PLUG`` aus; dessen Bausteine lesen die Laufdaten,
die eine vorige Op des Pakets zurückgab. Das Ops-Modul des
Testpakets ist zugleich das Beispiel der Doku."""

import json
from pathlib import Path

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

DOCS = Path(__file__).parents[1] / "docs"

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
        ISSUE, flow, "read", data={"quotes": ["Eins."]}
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


@pytest.mark.parametrize("language", ["de", "en"])
def test_documented_example_is_the_ops_module(language):
    doc = (DOCS / f"ablaufpakete.{language}.md").read_text(
        encoding="utf-8"
    )
    assert f"```python\n{OPS}```" in doc
