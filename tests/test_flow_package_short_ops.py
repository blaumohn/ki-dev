"""Paket mit eigener Operation in wenigen Zeilen
(ki-dev-ablauf-sd2d.15): das Modul nennt nur Funktionen; Befehle,
Laufmodell, leere Ablaufgrenzen und die Standard-Deutung der Antwort
liefert das Gerüst. Das Paket in Zielform liegt unter
``tests/flow_packages/kurz`` und ist zugleich das Beispiel der Doku."""

import json
import shutil
from pathlib import Path

import pytest
from plumbum import local

from ki_dev.cli import main
from ki_dev.flow.model import FlowError, load_flow_file
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.git.finalizer import StaticFinalizer
from ki_dev.run_store import RunStore
from ki_dev.runner import cli
from ki_dev.step import projection

SHORT = Path(__file__).parent / "flow_packages" / "kurz"

PATTERN_FLOW = '''\
name = "muster"
ops = "./muster"
templates = "muster"
pattern_catalog = ["ki_dev:review"]
start = "write"

[roles.worker]
beads = "none"
worktree = "write"

[roles.review]
beads = "none"
worktree = "read"

[vocabulary]
kinds = ["machine"]
events = ["counted"]
operations = ["count"]

[op.count]
do = "count_lines"
input = []
output = { lines = ["lines"] }
events = ["counted"]

[[phase]]
id = "write"
use = "write_review"
next = "count"

[phase.template]
write = "write"
review = "review"
again = "review"

[phase.role]
write = "worker"
review = "review"
correction = "worker"

[[state]]
id = "count"
kind = "machine"
operation = [{ do = "count" }]

[[transition]]
source = "count"
event = "counted"
target = "finished"
'''

PATTERN_TEMPLATES = {
    "write": "Schreiben: ${bead}\n\n${answer_done}\n",
    "review": "Prüfen: ${bead}\n\n${answer}\n",
    "decision-other": "Entscheidung: ${bead}\n",
    "write-again": "Weiter: ${bead}\n\n${answer_done}\n",
    "write-decision": "Blockade: ${bead}\n",
    "decision-changes": "Korrektur: ${bead}\n\n${answer_done}\n",
}

PASS = '{"event":"PASS","detail":"","requirement_ref":null}'


@pytest.fixture
def root(tmp_path, monkeypatch):
    root = tmp_path / "pakete"
    shutil.copytree(SHORT, root)
    monkeypatch.setenv("KI_DEV_FLOW_PATH", str(root))
    monkeypatch.chdir(tmp_path)
    issue = BeadInput(
        id="x-1", title="Zählen", description="D",
        design="E", acceptance_criteria="1. Ergebnis",
    )
    monkeypatch.setattr(cli, "read_issue", lambda *_: issue)
    monkeypatch.setattr(projection, "read_issue", lambda *_: issue)
    monkeypatch.setattr(cli, "_finalizer", lambda _: StaticFinalizer())
    work = tmp_path / "work"
    work.mkdir()
    (work / "notiz.txt").write_text("eins\nzwei\ndrei\n", "utf-8")
    with local.cwd(work):
        for args in (
            ("init", "-q"),
            ("config", "user.name", "test"),
            ("config", "user.email", "test@example.invalid"),
            ("commit", "--allow-empty", "-qm", "Basis"),
        ):
            local["git"][args].run(retcode=0, timeout=10)
    return root


@pytest.fixture
def pattern_package(root):
    (root / "muster.toml").write_text(PATTERN_FLOW, encoding="utf-8")
    shutil.copy(root / "kurz.py", root / "muster.py")
    templates = root / "templates" / "muster"
    templates.mkdir()
    for name, content in PATTERN_TEMPLATES.items():
        (templates / f"{name}.txt").write_text(content, "utf-8")
    return root / "muster.toml"


def invoke(capsys, *args, code=0):
    with pytest.raises(SystemExit) as raised:
        main(list(args))
    out, err = capsys.readouterr()
    assert raised.value.code == code, (out, err)
    return out, err


def profile(tmp_path, roles):
    work = tmp_path / "work"
    path = tmp_path / "mock.toml"
    path.write_text(
        f'workdir = {json.dumps(str(work))}\n'
        'access_profile = "write"\n'
        + "".join(
            f'[{role}]\nexecutor = "mock"\n'
            f'answers = {json.dumps(answers)}\n'
            for role, answers in roles.items()
        )
        + '[finalization]\n'
        f'target_workdir = {json.dumps(str(work))}\n'
        'target_ref = "HEAD"\ncommit_message = "Ergebnis"\n',
        encoding="utf-8",
    )
    return path


def start(capsys, tmp_path, flow, roles, run_id):
    runs = tmp_path / "runs"
    out, _ = invoke(
        capsys, "-f", flow, "start", "x-1",
        "--profile", str(profile(tmp_path, roles)),
        "--run-id", run_id, "--runs-dir", str(runs),
    )
    return json.loads(out), RunStore(runs, run_id)


def test_short_module_has_only_functions():
    text = (SHORT / "kurz.py").read_text(encoding="utf-8")
    assert len(text.splitlines()) <= 15
    assert "import" not in text
    assert "package_ops" not in text


def test_short_package_finishes_with_mock(root, tmp_path, capsys):
    result, store = start(
        capsys, tmp_path, "kurz", {"reader": ['{"event": "done"}']},
        "kurz",
    )
    assert result["status"] == "finished"
    assert result["state"] == "finished"
    assert store.load_record()["data"]["lines"] == 3


def test_answer_without_event_is_a_protocol_error(
    root, tmp_path, capsys,
):
    result, store = start(
        capsys, tmp_path, "kurz", {"reader": ['{"wert": 1}'] * 2},
        "falsch",
    )
    assert result["status"] != "finished"
    assert result["state"] == "read"
    assert len(list((store.run_dir / "rejected").glob("*.json"))) == 2


def test_step_prints_the_handoff_of_the_short_package(root, capsys):
    out, _ = invoke(capsys, "-f", "kurz", "step", "x-1", "read")
    assert out.startswith("Auftrag x-1")


def test_pattern_with_own_state_and_function_finishes(
    pattern_package, tmp_path, capsys,
):
    result, store = start(
        capsys, tmp_path, "muster",
        {"worker": ["{}"], "review": [PASS]}, "muster",
    )
    assert result["status"] == "finished"
    assert result["state"] == "finished"
    assert store.load_record()["data"]["lines"] == 3


def test_own_vocabulary_must_not_repeat_a_pattern_name(
    pattern_package,
):
    text = pattern_package.read_text(encoding="utf-8")
    pattern_package.write_text(
        text.replace('events = ["counted"]', 'events = ["done"]', 1),
        encoding="utf-8",
    )
    with pytest.raises(FlowError) as raised:
        load_flow_file(pattern_package)
    assert "vocabulary.events: done" in str(raised.value)
    assert "ki_dev:review" in str(raised.value)


def test_catalog_without_pattern_names_file_and_key(tmp_path):
    (tmp_path / "eigen.toml").write_text(
        '[vocabulary]\nkinds = ["final"]\nevents = []\n',
        encoding="utf-8",
    )
    path = tmp_path / "ablauf.toml"
    path.write_text(
        'name = "ablauf"\npattern_catalog = ["./eigen"]\n'
        'start = "finished"\n',
        encoding="utf-8",
    )
    with pytest.raises(FlowError) as raised:
        load_flow_file(path)
    message = str(raised.value)
    assert str(tmp_path / "eigen.toml") in message
    assert "[pattern]" in message


@pytest.mark.parametrize("command", ["start", "step"])
def test_missing_function_names_package_path_and_name(
    root, tmp_path, capsys, command,
):
    module = root / "kurz.py"
    module.write_text(
        module.read_text(encoding="utf-8").replace(
            "def count_lines", "def count_words"
        ),
        encoding="utf-8",
    )
    args = (
        ["start", "x-1", "--profile",
         str(profile(tmp_path, {"reader": []}))]
        if command == "start" else ["step", "x-1", "read"]
    )
    _, err = invoke(capsys, "-f", "kurz", *args, code=2)
    line = next(
        line for line in err.splitlines() if "count_lines" in line
    )
    assert str(module) in line
    assert "op.count" in line


@pytest.mark.parametrize("value", ["7", "None"])
@pytest.mark.parametrize("command", ["start", "step"])
def test_package_ops_that_is_not_callable_is_a_load_error(
    root, tmp_path, capsys, command, value,
):
    module = root / "kurz.py"
    module.write_text(
        module.read_text(encoding="utf-8")
        + f"\npackage_ops = {value}\n",
        encoding="utf-8",
    )
    args = (
        ["start", "x-1", "--profile",
         str(profile(tmp_path, {"reader": []}))]
        if command == "start" else ["step", "x-1", "read"]
    )
    _, err = invoke(capsys, "-f", "kurz", *args, code=2)
    line = next(
        line for line in err.splitlines() if "nicht aufrufbar" in line
    )
    assert str(module) in line
    assert "package_ops" in line
