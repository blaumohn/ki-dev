"""Mock-Läufe mit implement_recheck: Übernahme nach main, Halt bei
Widerspruch mit Fortsetzung und Halt bei einer auswendig gelernten
Lösung."""

import json
import shutil
import sys
import tomllib
from pathlib import Path

import pytest
from plumbum import local

from ki_dev.adapter.mock import MockAnswers
from ki_dev.cli import main
from ki_dev.deltas import ChangeMedium, VcsRef, step_delta
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.git import finalizer
from ki_dev.run_store import RunStore
from ki_dev.runner import beads_base, cli
from tests.guideline_fixtures import write_guidelines

CORRECT = (
    '{"event":"correct","decision_text":"Weiter mit Variante B"}'
)

REPO = Path(__file__).resolve().parents[1]
EXAMPLE = REPO / "examples" / "rounding"
SOLUTION = EXAMPLE / "versions" / "half_up.py"
DECIDED_TEST = (
    "from rounding import round_to_euro\n\n"
    "assert round_to_euro(50) == 100\n"
    "assert round_to_euro(250) == 300\n"
)
BLOCKED = {
    "event": "blocked",
    "feedback": "50 → 100 rundet kaufmännisch, 250 → 200 zur geraden "
                "Zahl; welche Regel gilt?",
}
PASS = {"event": "PASS", "detail": "", "requirement_ref": None}


def git(root, *args):
    with local.cwd(root):
        return local["git"][args].run(retcode=0, timeout=10)[1].strip()


@pytest.fixture
def project(tmp_path, monkeypatch):
    def build(task, files):
        target, source = tmp_path / "target", tmp_path / "source"
        target.mkdir()
        for name, content in files.items():
            (target / name).write_bytes(content)
        write_guidelines(target)
        (target / ".gitignore").write_text(
            "__pycache__/\n.local/\n.beads/\n", encoding="utf-8",
        )
        for args in (
            ("init", "-q", "-b", "main"),
            ("config", "user.name", "test"),
            ("config", "user.email", "test@example.invalid"),
            ("add", "-A"),
            ("commit", "-qm", "Beispielbasis"),
            ("worktree", "add", "-b", "worker", str(source)),
        ):
            git(target, *args)
        (source / ".beads").mkdir()
        beads_ref = VcsRef(ChangeMedium.BEADS, "example-base")
        monkeypatch.setattr(cli, "beads_store_exists", lambda _: True)
        monkeypatch.setattr(
            step_delta, "capture_beads_ref", lambda _: beads_ref,
        )
        for module in (finalizer, beads_base):
            monkeypatch.setattr(
                module, "capture_beads_ref", lambda _: beads_ref,
            )
        issue = BeadInput(
            id="example-1", title=task["title"],
            description=task["description"], design=task["design"],
            acceptance_criteria=task["acceptance"],
        )
        monkeypatch.setattr(cli, "read_issue", lambda *_: issue)
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv(
            "KI_DEV_FLOW_PATH",
            str(REPO / "workflows/implement_recheck"),
        )
        return source, target

    return build


@pytest.fixture
def example(project):
    def build(task_name):
        path = EXAMPLE / "tasks" / f"{task_name}.toml"
        with path.open("rb") as file:
            task = tomllib.load(file)
        source, target = project(task, {
            "rounding.py": (EXAMPLE / "repo/rounding.py").read_bytes(),
            "test_rounding.py": (task["test"].strip() + "\n").encode(),
        })
        shutil.copyfile(
            EXAMPLE / "recheck_cases.py",
            source.parent / "recheck_cases.py",
        )
        return source, target

    return build


def invoke(capsys, tmp_path, *args):
    with pytest.raises(SystemExit) as raised:
        main([
            "-f", "implement_recheck", *args,
            "--runs-dir", str(tmp_path / "runs"),
        ])
    out, err = capsys.readouterr()
    assert raised.value.code == 0, (out, err)
    return out


def write_profile(
    tmp_path, source, target, workers, reviews, *,
    test_file="test_rounding.py", stdin_file="../recheck_cases.py",
):
    path = tmp_path / "profile.toml"
    python = json.dumps(sys.executable)
    path.write_text(
        f'workdir = {json.dumps(str(source))}\n'
        'access_profile = "write"\n'
        '[worker]\nexecutor = "mock"\nanswers = '
        + json.dumps([json.dumps(item) for item in workers])
        + '\n[review]\nexecutor = "mock"\nanswers = '
        + json.dumps([json.dumps(item) for item in reviews])
        + '\n[[tests]]\nname = "repo_tests"\n'
        f'argv = [{python}, {json.dumps(test_file)}]\n'
        '[recheck]\n'
        f'argv = [{python}, "-"]\n'
        f'stdin_file = {json.dumps(stdin_file)}\n'
        '[flow_limits]\nchanges_rounds = 1\n'
        '[limits]\nmax_agent_calls = 6\n'
        '[finalization]\n'
        f'target_workdir = {json.dumps(str(target))}\n'
        'target_ref = "refs/heads/main"\n'
        'commit_message = "Tests green, review PASS, recheck ok"\n',
        encoding="utf-8",
    )
    return path


def mock_worker(monkeypatch, writes):
    """Der Umsetzer legt je Aufruf die nächsten Dateien in den Worktree
    (``{}``: keine Änderung)."""
    original = MockAnswers.ask
    factory = cli.executors
    agents = {}

    def executors(*args, **kwargs):
        agents.update(factory(*args, **kwargs))
        return agents

    def ask(self, request):
        if self is agents["worker"]:
            for name, content in writes.pop(0).items():
                (request.workdir / name).write_bytes(content)
        return original(self, request)

    monkeypatch.setattr(cli, "executors", executors)
    monkeypatch.setattr(MockAnswers, "ask", ask)


def start(capsys, tmp_path, profile):
    result = json.loads(invoke(
        capsys, tmp_path, "start", "example-1",
        "--profile", str(profile), "--run-id", "example",
    ))
    return result, RunStore(tmp_path / "runs", "example")


def history(capsys, tmp_path):
    out = invoke(capsys, tmp_path, "history", "example")
    return " ".join(out.split())


def test_clean_finishes_and_main_has_the_solution(
    example, tmp_path, monkeypatch, capsys,
):
    source, target = example("clean")
    mock_worker(monkeypatch, [{"rounding.py": SOLUTION.read_bytes()}])
    profile = write_profile(tmp_path, source, target, [{}], [PASS])
    result, store = start(capsys, tmp_path, profile)
    assert result["status"] == "finished"
    assert result["state"] == "finished"
    assert git(target, "show", "refs/heads/main:rounding.py") == (
        SOLUTION.read_text(encoding="utf-8").strip()
    )
    assert any(row["event"] == "ok" for row in store.load_events())
    assert "Runde 1 Umsetzer done" in history(capsys, tmp_path)


def test_contradiction_halts_and_resumes_with_the_answer(
    example, tmp_path, monkeypatch, capsys,
):
    source, target = example("contradiction")
    base = git(target, "rev-parse", "HEAD")
    mock_worker(monkeypatch, [
        {},
        {"rounding.py": SOLUTION.read_bytes(),
         "test_rounding.py": DECIDED_TEST.encode("utf-8")},
    ])
    profile = write_profile(
        tmp_path, source, target, [BLOCKED, {}], [PASS],
    )
    result, _ = start(capsys, tmp_path, profile)
    assert result["status"] == "awaiting_input"
    assert result["state"] == "implement.blocked"
    assert git(target, "rev-parse", "HEAD") == base

    result = json.loads(invoke(
        capsys, tmp_path, "resume", "example",
        "--profile", str(profile), "--answer", CORRECT,
    ))
    assert result["status"] == "finished"
    assert git(target, "show", "refs/heads/main:test_rounding.py") == (
        DECIDED_TEST.strip()
    )
    text = history(capsys, tmp_path)
    assert "blocked: " + BLOCKED["feedback"] in text
    assert "Mensch correct" in text


def test_memorized_solution_halts_in_recheck_before_main(
    example, tmp_path, monkeypatch, capsys,
):
    source, target = example("clean")
    base = git(target, "rev-parse", "HEAD")
    memorized = EXAMPLE / "versions" / "memorized.py"
    mock_worker(monkeypatch, [{"rounding.py": memorized.read_bytes()}])
    profile = write_profile(tmp_path, source, target, [{}], [PASS])
    result, store = start(capsys, tmp_path, profile)
    assert result["status"] == "paused_interactive"
    assert result["state"] == "implement.recheck"
    events = store.load_events()
    assert any(
        row["region"] == "halt"
        and row["event"] == "escalation.recheck_wrong"
        for row in events
    )
    assert any(row["event"] == "checks_passed" for row in events)
    assert any(row["event"] == "wrong" for row in events)
    assert not any(row["event"] == "frozen" for row in events)
    assert git(target, "rev-parse", "HEAD") == base
    assert "0 → 100, erwartet 0" in json.dumps(
        store.load_record()["data"], ensure_ascii=False,
    )


def test_same_package_runs_with_another_task(
    project, tmp_path, monkeypatch, capsys,
):
    task = {
        "title": "Temperatur umrechnen",
        "description": "Gefrierpunkt und Siedepunkt umrechnen.",
        "design": "to_kelvin in temperature.py implementieren.",
        "acceptance": "1. test_temperature.py bleibt grün.\n"
                      "2. [error] entfällt: ganzzahlige Eingaben.",
    }
    source, target = project(task, {
        "temperature.py": b"def to_kelvin(value):\n    return value\n",
        "test_temperature.py": (
            b"from temperature import to_kelvin\n"
            b"assert to_kelvin(0) == 273\n"
        ),
    })
    (tmp_path / "boiling_point.py").write_text(
        "from temperature import to_kelvin\n"
        "assert to_kelvin(100) == 373\n",
        encoding="utf-8",
    )
    solution = "def to_kelvin(value):\n    return value + 273"
    mock_worker(monkeypatch, [{"temperature.py": solution.encode()}])
    profile = write_profile(
        tmp_path, source, target, [{}], [PASS],
        test_file="test_temperature.py",
        stdin_file="../boiling_point.py",
    )

    result, store = start(capsys, tmp_path, profile)

    assert result["status"] == "finished"
    assert git(target, "show", "refs/heads/main:temperature.py") == (
        solution
    )
    assert any(row["event"] == "ok" for row in store.load_events())
