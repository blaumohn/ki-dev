"""Das Doku-Beispiel ``workflows/kurz`` bindet eine eigene Operation
und ein eigenes Übergabefeld ein. Das Gerüst liefert Befehle, Laufmodell
und die Standard-Deutung der Antwort."""

import json
import shutil
from pathlib import Path

import pytest
from plumbum import local

from ki_dev.cli import main
from ki_dev.flow.model import FlowError, load_flow_file
from ki_dev.handoff import projection
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.git.finalizer import StaticFinalizer
from ki_dev.run_store import RunStore
from ki_dev.runner import cli
from tests.turn_helpers import project_turn

SHORT = Path(__file__).parents[1] / "workflows" / "kurz"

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
params = { threshold = 0.8 }

[[phase]]
id = "write"
use = "write_review"
next = "count"

[phase.template]
write = "write"
review = "review"
again = "review"
correction = "decision-changes"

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


def test_short_package_finishes_with_mock(root, tmp_path, capsys):
    result, store = start(
        capsys, tmp_path, "kurz", {"reader": ['{"event": "done"}']},
        "kurz",
    )
    assert result["status"] == "finished"
    assert result["state"] == "finished"
    assert store.load_record()["data"]["lines"] == 3
    turns = store.run_dir / "handoffs" / "turns"
    (handoff,) = turns.glob("*-reader.md")
    assert "notiz.txt hat 3 Zeilen." in handoff.read_text("utf-8")


@pytest.mark.parametrize("answer", [
    '{"wert": 1}',
    '{"event": "done", "wert": 1}',
])
def test_default_answer_only_accepts_event(
    root, tmp_path, capsys, answer,
):
    result, store = start(
        capsys, tmp_path, "kurz", {"reader": [answer] * 2},
        "falsch",
    )
    assert result["status"] != "finished"
    assert result["state"] == "read"
    assert len(list((store.run_dir / "rejected").glob("*.json"))) == 2


def test_projection_renders_the_handoff_of_the_short_package(root):
    counted = '{"event": "counted", "lines": 3}'
    text = project_turn("kurz", "read", (("count", counted),)).text
    assert text.startswith("Auftrag x-1")
    assert "notiz.txt hat 3 Zeilen." in text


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


def test_missing_function_names_package_path_and_name(
    root, tmp_path, capsys,
):
    module = root / "kurz.py"
    module.write_text(
        module.read_text(encoding="utf-8").replace(
            "def count_lines", "def count_words"
        ),
        encoding="utf-8",
    )
    args = [
        "start", "x-1", "--profile",
        str(profile(tmp_path, {"reader": []})),
    ]
    _, err = invoke(capsys, "-f", "kurz", *args, code=2)
    line = next(
        line for line in err.splitlines() if "count_lines" in line
    )
    assert str(module) in line
    assert "op.count" in line


@pytest.mark.parametrize("value", ["7", "None"])
def test_package_ops_that_is_not_callable_is_a_load_error(
    root, tmp_path, capsys, value,
):
    module = root / "kurz.py"
    module.write_text(
        module.read_text(encoding="utf-8")
        + f"\npackage_ops = {value}\n",
        encoding="utf-8",
    )
    args = [
        "start", "x-1", "--profile",
        str(profile(tmp_path, {"reader": []})),
    ]
    _, err = invoke(capsys, "-f", "kurz", *args, code=2)
    line = next(
        line for line in err.splitlines() if "nicht aufrufbar" in line
    )
    assert str(module) in line
    assert "package_ops" in line


@pytest.fixture
def param_package(root):
    module = root / "kurz.py"
    module.write_text(
        module.read_text(encoding="utf-8")
        + '\n\n_original = count_lines\n\n'
        'def count_lines(ctx):\n'
        '    return {**_original(ctx), "seen_params": ctx.params}\n',
        encoding="utf-8",
    )
    path = root / "kurz.toml"
    path.write_text(path.read_text(encoding="utf-8").replace(
        'output = { lines = ["lines"] }',
        'output = { lines = ["lines"], seen_params = ["seen_params"] }',
    ), encoding="utf-8")
    return path


DEFAULT_PARAMS = (
    'threshold = 0.8, cap = 3, label = "Probe", enabled = true'
)


def add_binding_params(path, values):
    path.write_text(path.read_text(encoding="utf-8").replace(
        '[op.count]\n', f'[op.count]\nparams = {{ {values} }}\n',
    ), encoding="utf-8")


@pytest.mark.parametrize(("defaults", "override", "expected"), [
    (None, "", {}),
    (DEFAULT_PARAMS, "", {
        "threshold": 0.8, "cap": 3, "label": "Probe", "enabled": True,
    }),
    (DEFAULT_PARAMS, "threshold = 2\nenabled = false\n", {
        "threshold": 2, "cap": 3, "label": "Probe", "enabled": False,
    }),
])
def test_function_receives_effective_params_and_status_shows_overrides(
    param_package, tmp_path, capsys, defaults, override, expected,
):
    if defaults is not None:
        add_binding_params(param_package, defaults)
    path = profile(tmp_path, {"reader": ['{"event": "done"}']})
    if override:
        with path.open("a", encoding="utf-8") as target:
            target.write("[params.count]\n" + override)
    runs = tmp_path / "runs"
    invoke(
        capsys, "-f", "kurz", "start", "x-1",
        "--profile", str(path), "--run-id", "params",
        "--runs-dir", str(runs),
    )
    record = RunStore(runs, "params").load_record()
    assert record["data"]["seen_params"] == expected
    out, _ = invoke(
        capsys, "-f", "kurz", "status", "params",
        "--runs-dir", str(runs),
    )
    overrides = {"count": {"threshold": 2, "enabled": False}}
    status = json.loads(out)
    assert status.get("params", {}) == (overrides if override else {})


@pytest.mark.parametrize(("defaults", "table", "setting", "field"), [
    (True, "missing", 'cap = 3', "params.missing.cap"),
    (True, "turn", 'cap = 3', "params.turn.cap"),
    (False, "count", 'cap = 3', "params.count.cap"),
    (True, "count", 'unknown = 3', "params.count.unknown"),
    (True, "count", 'cap = "vertraulich"', "params.count.cap"),
    (True, "count", 'threshold = true', "params.count.threshold"),
    (True, "count", 'cap = 3.0', "params.count.cap"),
    (True, "count", 'enabled = 1', "params.count.enabled"),
    (True, "count", 'label = ["vertraulich"]', "params.count.label"),
])
def test_invalid_profile_params_are_rejected_before_effects(
    param_package, tmp_path, capsys, monkeypatch,
    defaults, table, setting, field,
):
    if defaults:
        add_binding_params(param_package, DEFAULT_PARAMS)
    path = profile(tmp_path, {"reader": []})
    with path.open("a", encoding="utf-8") as target:
        target.write(f"[params.{table}]\n{setting}\n")
    monkeypatch.setattr(
        cli, "read_issue", lambda *_: pytest.fail("Bead-Zugriff"),
    )
    runs = tmp_path / "runs"
    _, err = invoke(
        capsys, "-f", "kurz", "start", "x-1", "--profile", str(path),
        "--runs-dir", str(runs), code=2,
    )
    assert f"{field}:" in err
    assert "vertraulich" not in err
    assert not runs.exists()


@pytest.mark.parametrize(
    "value", ["[1]", "{ nested = 1 }", "2026-11-25"]
)
def test_non_scalar_binding_param_names_flow_and_operation(
    param_package, value,
):
    add_binding_params(param_package, f"threshold = {value}")
    message = r"kurz\.toml:.*op\.count\.params"
    with pytest.raises(FlowError, match=message):
        load_flow_file(param_package)
