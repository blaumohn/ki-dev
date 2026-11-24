"""Beispielpaket schichten: Korrektur, direkter Durchlauf und Halt."""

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
from ki_dev.runner import cli
from tests.guideline_fixtures import write_guidelines

REPO = Path(__file__).resolve().parents[1]
EXAMPLE = REPO / "examples" / "schichten"
COUNTEREXAMPLE = '3 verletzt: "Café" → "caf", erwartet "cafe"'


@pytest.fixture
def example_run(tmp_path, monkeypatch):
    target = tmp_path / "target"
    source = tmp_path / "source"
    shutil.copytree(EXAMPLE / "repo", target)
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
    # Der Auftrag kommt aus der Datei; eine Dolt-Datenbank braucht
    # dieser dateibasierte Versuch nicht. Ihre Referenz bleibt konstant.
    (source / ".beads").mkdir()
    beads_ref = VcsRef(ChangeMedium.BEADS, "example-base")
    monkeypatch.setattr(cli, "beads_store_exists", lambda _: True)
    monkeypatch.setattr(
        step_delta, "capture_beads_ref", lambda _: beads_ref,
    )
    monkeypatch.setattr(
        finalizer, "capture_beads_ref", lambda _: beads_ref,
    )
    with (EXAMPLE / "vorgang.toml").open("rb") as handle:
        task = tomllib.load(handle)
    issue = BeadInput(
        id="example-1", title=task["title"],
        description=task["description"], design=task["design"],
        acceptance_criteria=task["acceptance"],
    )
    monkeypatch.setattr(cli, "read_issue", lambda *_: issue)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv(
        "KI_DEV_FLOW_PATH", str(REPO / "workflows/schichten"),
    )
    return source, target


def git(root, *args):
    with local.cwd(root):
        return local["git"][args].run(retcode=0, timeout=10)[1].strip()


def invoke(capsys, tmp_path, *args):
    with pytest.raises(SystemExit) as raised:
        main([
            "-f", "schichten", *args,
            "--runs-dir", str(tmp_path / "runs"),
        ])
    out, err = capsys.readouterr()
    assert raised.value.code == 0, (out, err)
    return out


def run_example(
    example_run, tmp_path, monkeypatch, capsys, versions, reviews,
):
    source, target = example_run
    path = tmp_path / "profile.toml"
    path.write_text(
        f'workdir = {json.dumps(str(source))}\n'
        'access_profile = "write"\n'
        '[worker]\nexecutor = "mock"\nanswers = ['
        + ", ".join("'{}'" for _ in versions)
        + ']\n[review]\nexecutor = "mock"\nanswers = ['
        + ", ".join(json.dumps(json.dumps(item)) for item in reviews)
        + ']\n[[tests]]\nname = "test_slug"\n'
        f'argv = [{json.dumps(sys.executable)}, "test_slug.py"]\n'
        '[flow_limits]\nchanges_rounds = 2\n'
        '[limits]\nmax_agent_calls = 10\n'
        '[finalization]\n'
        f'target_workdir = {json.dumps(str(target))}\n'
        'target_ref = "refs/heads/main"\n'
        'commit_message = "Tests green, review PASS"\n',
        encoding="utf-8",
    )
    original = MockAnswers.ask
    factory = cli.executors
    agents = {}
    writes, review_prompts = [], []

    def executors(*args, **kwargs):
        agents.update(factory(*args, **kwargs))
        return agents

    monkeypatch.setattr(cli, "executors", executors)

    def ask(self, request):
        if self is agents["worker"]:
            version = versions[len(writes)]
            shutil.copyfile(EXAMPLE / "fassungen" / version,
                            request.workdir / "slug.py")
            writes.append(version)
        elif self is agents["review"]:
            review_prompts.append(request.prompt)
        return original(self, request)

    monkeypatch.setattr(MockAnswers, "ask", ask)
    result = json.loads(invoke(
        capsys, tmp_path, "start", "example-1", "--profile", str(path),
        "--run-id", "example",
    ))
    store = RunStore(tmp_path / "runs", "example")
    return result, store, writes, review_prompts


def verdict(event="PASS", detail="", requirement_ref=None):
    rules = {str(number): "erfüllt" for number in range(1, 11)}
    if requirement_ref is not None:
        rules[requirement_ref.removeprefix("AC")] = detail
    elif event == "decision":
        rules["3"] = "nicht entscheidbar: " + detail
    return {
        "event": event, "detail": detail,
        "requirement_ref": requirement_ref,
        "answers": {
            "rule_by_rule": "\n".join(
                f"{number}. {answer}"
                for number, answer in rules.items()
            ),
        },
        "observations": [],
    }


def assert_integrated_solution(example_run):
    source, target = example_run
    expected = (EXAMPLE / "fassungen/loesung.py").read_bytes()
    assert (target / "slug.py").read_bytes() == expected
    assert git(target, "show", "refs/heads/main:slug.py") == (
        expected.decode("utf-8").strip()
    )
    assert (target / "test_slug.py").read_bytes() == (
        EXAMPLE / "repo/test_slug.py"
    ).read_bytes()
    assert git(target, "status", "--porcelain") == ""
    assert git(source, "rev-parse", "HEAD^{tree}") == git(
        target, "rev-parse", "HEAD^{tree}",
    )


def test_finding_correction_and_history(
    example_run, tmp_path, monkeypatch, capsys,
):
    versions = ["stolper_akzent.py", "loesung.py"]
    result, store, writes, reviews = run_example(
        example_run, tmp_path, monkeypatch, capsys, versions,
        [verdict("fix", COUNTEREXAMPLE, "AC3"), verdict()],
    )
    assert result["status"] == "finished"
    assert result["state"] == "finished"
    assert writes == versions
    assert len(reviews) == 2
    assert_integrated_solution(example_run)
    events = store.load_events()
    assert sum(row["event"] == "checks_passed" for row in events) == 2
    history = " ".join(invoke(
        capsys, tmp_path, "history", "example",
    ).split())
    for text in ("Runde 1", "Runde 2", "fix (AC3)", COUNTEREXAMPLE,
                 "PASS", "test_slug bestanden"):
        assert text in history


def test_solution_finishes_after_one_review(
    example_run, tmp_path, monkeypatch, capsys,
):
    result, store, writes, reviews = run_example(
        example_run, tmp_path, monkeypatch, capsys,
        ["loesung.py"], [verdict()],
    )
    assert result["status"] == "finished"
    assert result["state"] == "finished"
    assert writes == ["loesung.py"]
    assert len(reviews) == 1
    assert not any(row["event"] == "fix" for row in store.load_events())
    assert_integrated_solution(example_run)


def test_undecidable_review_awaits_input_in_halt(
    example_run, tmp_path, monkeypatch, capsys,
):
    _, target = example_run
    base = git(target, "rev-parse", "HEAD")
    result, store, writes, reviews = run_example(
        example_run, tmp_path, monkeypatch, capsys,
        ["loesung.py"], [verdict("decision", "Akzentregel unklar")],
    )
    assert result["status"] == "awaiting_input"
    assert result["state"] == "implement.decision"
    assert writes == ["loesung.py"]
    assert len(reviews) == 1
    events = store.load_events()
    assert any(row["event"] == "decision" for row in events)
    assert any(
        row["region"] == "halt"
        and row["event"] == "answer_pending"
        and row["target"] == "awaiting_input"
        for row in events
    )
    assert git(target, "rev-parse", "HEAD") == base
    history = " ".join(invoke(
        capsys, tmp_path, "history", "example",
    ).split())
    assert "nicht entscheidbar" in history


def test_missing_rule_by_rule_is_a_protocol_error_in_run(
    example_run, tmp_path, monkeypatch, capsys,
):
    _, target = example_run
    base = git(target, "rev-parse", "HEAD")
    invalid = verdict()
    invalid["answers"] = {}
    result, store, writes, reviews = run_example(
        example_run, tmp_path, monkeypatch, capsys,
        ["loesung.py"], [invalid] * 3,
    )
    assert result["status"] == "stopped"
    assert writes == ["loesung.py"]
    assert len(reviews) == 3
    events = store.load_events()
    errors = [
        row for row in events
        if row["region"] == "operation"
        and row["event"] == "protocol_error"
    ]
    assert len(errors) == 3
    assert all(
        "answers.rule_by_rule" in row["reason"] for row in errors
    )
    assert not any(row["event"] == "PASS" for row in events)
    assert git(target, "rev-parse", "HEAD") == base
