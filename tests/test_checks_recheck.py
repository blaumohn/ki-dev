"""Ergebnisse und stdin der gebundenen Prüfung aus dem Profil."""

import json
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

from ki_dev.adapter.executors import (
    ContainerProcess,
    TurnResult,
    TurnStatus,
)
from ki_dev.flow.binding import Binding
from ki_dev.flow.model import load_flow, parse_flow
from ki_dev.flow.review_flow import ReviewFlow
from ki_dev.flow_ops.review.answers import ReviewOps
from ki_dev.handoff.package import Call
from ki_dev.handoff.turn import bind_package
from ki_dev.ops.checks.recheck import Recheck
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.run_store import RunStore
from ki_dev.runner import cli
from ki_dev.runner.bound import BoundOperations
from ki_dev.runner.container import container_process
from ki_dev.runner.protocol import RunModel
from tests.handoff_fixtures import _git, _preflight_project

pytestmark = pytest.mark.usefixtures("image_present")


@pytest.fixture
def workdir(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    return work


def _run(workdir, config=None, process=None):
    ops = ReviewOps(ReviewFlow(load_flow("implement")))
    values = None if config is None else {"timeout_s": 10, **config}
    check = Recheck.from_profile(values, workdir, process)
    binding = Binding(
        "checks.recheck", (), {"wrong": ["wrong"]},
        events=("ok", "wrong"),
    )
    catalog = ops.catalog(Call(BeadInput(), recheck=check))
    operations = BoundOperations(
        {"recheck": binding}, catalog,
    )
    artifact = operations.execute("recheck", {})
    update, event = operations.accept("recheck", artifact)
    return event, update["wrong"]


def test_exit_zero_is_ok(workdir):
    argv = [sys.executable, "-c", "print('bestanden')"]
    assert _run(workdir, {"argv": argv}) == ("ok", [])


def test_exit_one_reports_at_most_twenty_stdout_lines(workdir):
    argv = [
        sys.executable, "-c",
        "import sys\n"
        "print('nur stderr', file=sys.stderr)\n"
        "for i in range(25): print(f'Fall {i}')\n"
        "sys.exit(1)\n",
    ]
    assert _run(workdir, {"argv": argv}) == (
        "wrong", [f"Fall {i}" for i in range(20)],
    )


def test_time_limit_reports_one_line(workdir):
    argv = [sys.executable, "-c", "import time; time.sleep(10)"]
    event, wrong = _run(workdir, {"argv": argv, "timeout_s": 0.1})
    assert event == "wrong"
    assert len(wrong) == 1
    assert "Zeitgrenze" in wrong[0]


def test_missing_table_reports_one_line(workdir):
    event, wrong = _run(workdir)
    assert event == "wrong"
    assert len(wrong) == 1
    assert "[recheck] fehlt" in wrong[0]


def test_missing_program_reports_start_error(workdir):
    event, wrong = _run(workdir, {"argv": ["./fehlt"]})
    assert event == "wrong"
    assert len(wrong) == 1
    assert "Prozessstart fehlgeschlagen" in wrong[0]


@pytest.mark.parametrize("stdin_file", ["cases.py", "../link.py"])
def test_rejects_stdin_inside_workdir(workdir, stdin_file):
    script = workdir / "cases.py"
    script.write_text("pass\n", encoding="utf-8")
    (workdir.parent / "link.py").symlink_to(script)
    event, wrong = _run(workdir, {
        "argv": [sys.executable, "-"], "stdin_file": stdin_file,
    })
    assert event == "wrong"
    assert len(wrong) == 1
    assert "außerhalb des Arbeitsordners" in wrong[0]


def test_local_process_reads_script_from_stdin_in_workdir(workdir):
    script = workdir.parent / "cases.py"
    script.write_text(
        "import sys\nfrom pathlib import Path\n"
        "print(Path.cwd())\nsys.exit(1)\n",
        encoding="utf-8",
    )
    assert _run(workdir, {
        "argv": [sys.executable, "-"], "stdin_file": "../cases.py",
    }) == ("wrong", [str(workdir.resolve())])


def test_runner_projects_recheck_result_from_profile(
    workdir, tmp_path, monkeypatch,
):
    flow = parse_flow({
        "name": "check_example", "ops": "ki_dev.flow_ops.review",
        "start": "check", "final": ["finished"],
        "vocabulary": {
            "kinds": ["machine", "final"],
            "events": ["ok", "wrong"], "operations": ["check"],
        },
        "op": {"check": {
            "do": "checks.recheck", "input": [],
            "output": {"wrong": ["wrong"]}, "events": ["ok", "wrong"],
        }},
        "state": [
            {"id": "check", "kind": "machine",
             "operation": [{"do": "check"}]},
            {"id": "finished", "kind": "final"},
        ],
        "transition": [
            {"source": "check", "event": event, "target": "finished"}
            for event in ("ok", "wrong")
        ],
    })
    _preflight_project(workdir, checks="[]")
    script = tmp_path / "cases.py"
    script.write_text(
        "import sys\nprint('Fall aus stdin')\nsys.exit(1)\n",
        encoding="utf-8",
    )
    profile = tmp_path / "profiles" / "profile.toml"
    profile.parent.mkdir()
    profile.write_text(
        f'workdir = {json.dumps(str(workdir))}\n'
        'access_profile = "write"\n[finalization]\n'
        f'target_workdir = {json.dumps(str(workdir))}\n'
        'target_ref = "refs/heads/main"\ncommit_message = "Test"\n'
        '[recheck]\n'
        f'argv = {json.dumps([sys.executable, "-"])}\n'
        'stdin_file = "../cases.py"\n',
        encoding="utf-8",
    )
    issue = BeadInput(
        id="x-1", title="Prüfung", description="Nachrechnen",
    )
    monkeypatch.setattr(cli, "read_issue", lambda *_: issue)
    monkeypatch.setattr(ReviewOps, "model", RunModel)
    runs = tmp_path / "runs"
    result = cli.start_run(
        flow, bind_package(flow), "x-1", str(profile), "check", runs)
    assert result["status"] == "finished"
    data = RunStore(runs, "check").load_record()["data"]
    assert data["wrong"] == ["Fall aus stdin"]


def test_container_process_receives_stdin_without_file_path(workdir):
    _git(workdir, "init", "-q")
    script = workdir.parent / "cases.py"
    reference = workdir.parent / "reference"
    reference.mkdir()
    content = "print('falsche Rundung: fünf')\r\n"
    script.write_bytes(content.encode("utf-8"))
    calls = []

    def container(argv, *, stdin, cwd, timeout_s):
        calls.append((argv, stdin, cwd, timeout_s, list(cwd.iterdir())))
        return TurnResult(
            TurnStatus.NONZERO_EXIT, 1, "falsche Rundung\n",
            "", (), 0.0,
        )

    argv = ["python3", "-"]
    process = Mock(
        side_effect=container, references=(reference.resolve(),),
    )
    assert _run(workdir, {
        "argv": argv, "stdin_file": "../cases.py", "timeout_s": 12,
    }, process) == ("wrong", ["falsche Rundung"])
    root = workdir.resolve()
    assert calls == [(argv, content, root, 12, [root / ".git"])]


@pytest.mark.parametrize(
    "stdin_file", ["../reference/nested/cases.py", "../link.py"],
)
def test_container_rejects_stdin_in_mounted_reference(
    workdir, tmp_path, stdin_file, monkeypatch,
):
    reference = tmp_path / "reference"
    script = reference / "nested" / "cases.py"
    script.parent.mkdir(parents=True)
    script.write_text("pass\n", encoding="utf-8")
    (tmp_path / "link.py").symlink_to(script)
    launcher = tmp_path / "launcher"
    launcher.touch()
    process = container_process({
        "launcher": str(launcher),
        "references": [str(reference.resolve())],
    }, "agent:test")
    run = Mock()
    monkeypatch.setattr(ContainerProcess, "__call__", run)

    event, wrong = _run(workdir, {
        "argv": ["python3", "-"], "stdin_file": stdin_file,
    }, process)
    assert event == "wrong"
    assert len(wrong) == 1
    assert "[container].references" in wrong[0]
    assert str(script.resolve()) in wrong[0]
    run.assert_not_called()


@pytest.fixture
def linked_worktree(tmp_path):
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    _preflight_project(checkout, checks="[]")
    worktree = tmp_path / "linked"
    _git(checkout, "worktree", "add", "-q", "--detach", str(worktree))
    return worktree, checkout / ".git"


@pytest.mark.parametrize("use_symlink", [False, True])
def test_container_rejects_stdin_in_shared_git_dir(
    linked_worktree, tmp_path, use_symlink,
):
    worktree, git_dir = linked_worktree
    script = git_dir / "cases.py"
    script.write_text("pass\n", encoding="utf-8")
    path = script
    if use_symlink:
        path = tmp_path / "link.py"
        path.symlink_to(script)
    process = Mock(
        references=(), side_effect=AssertionError("Containerstart"),
    )

    event, wrong = _run(worktree, {
        "argv": ["python3", "-"],
        "stdin_file": f"../{path.relative_to(tmp_path)}",
    }, process)
    assert event == "wrong"
    assert len(wrong) == 1
    assert "gemeinsamen Git-Verzeichnisses" in wrong[0]
    assert str(script.resolve()) in wrong[0]
    process.assert_not_called()


@pytest.mark.parametrize(("location", "reason"), [
    ("workdir", "außerhalb des Arbeitsordners"),
    ("reference", "außerhalb von [container].references"),
    ("git_dir", "außerhalb des gemeinsamen Git-Verzeichnisses"),
])
def test_stdin_rejects_case_alias_of_protected_directory(
    linked_worktree, tmp_path, location, reason, monkeypatch,
):
    worktree, git_dir = linked_worktree
    reference = tmp_path / "reference"
    reference.mkdir()
    directory = {
        "workdir": worktree, "reference": reference, "git_dir": git_dir,
    }[location]
    alias = directory.with_name(directory.name.upper())
    (directory / "cases.py").write_text("pass\n", encoding="utf-8")
    stat = Path.stat

    def case_insensitive_stat(path, **kwargs):
        if path.is_relative_to(alias):
            path = directory / path.relative_to(alias)
        return stat(path, **kwargs)

    monkeypatch.setattr(Path, "stat", case_insensitive_stat)
    process = Mock(
        references=(reference.resolve(),),
        side_effect=AssertionError("Containerstart"),
    )
    event, wrong = _run(worktree, {
        "argv": [sys.executable, "-"],
        "stdin_file": f"../{alias.relative_to(tmp_path)}/cases.py",
    }, process if location != "workdir" else None)
    assert event == "wrong"
    assert len(wrong) == 1
    assert reason in wrong[0]
    process.assert_not_called()


def test_container_rejects_stdin_if_git_mount_is_unknown(workdir):
    script = workdir.parent / "cases.py"
    script.write_text("pass\n", encoding="utf-8")
    process = Mock(
        references=(), side_effect=AssertionError("Containerstart"),
    )
    event, wrong = _run(workdir, {
        "argv": ["python3", "-"], "stdin_file": "../cases.py",
    }, process)
    assert event == "wrong"
    assert len(wrong) == 1
    assert "Git-Mount nicht ermittelbar" in wrong[0]
    assert str(script.resolve()) in wrong[0]
    process.assert_not_called()


@pytest.mark.parametrize(("status", "code", "reason"), [
    (TurnStatus.TIMEOUT, None, "Zeitgrenze"),
    (TurnStatus.START_ERROR, 1, "Prozessstart"),
])
def test_container_error_reports_reason(workdir, status, code, reason):
    result = TurnResult(status, code, "", "", (), 1.0)
    event, wrong = _run(
        workdir, {"argv": ["python3", "-"]},
        Mock(return_value=result, references=()),
    )
    assert event == "wrong"
    assert len(wrong) == 1
    assert reason in wrong[0]


@pytest.mark.parametrize(("content", "reason"), [
    (None, "nicht lesbar"),
    (b"# coding: latin-1\nprint('\xe9')\n", "kein gültiges UTF-8"),
])
def test_unreadable_stdin_file_reports_path(workdir, content, reason):
    script = workdir.parent / "unlesbar.py"
    if content is not None:
        script.write_bytes(content)
    event, wrong = _run(workdir, {
        "argv": [sys.executable, "-"], "stdin_file": "../unlesbar.py",
    })
    assert event == "wrong"
    assert len(wrong) == 1
    assert reason in wrong[0]
    assert str(script.resolve()) in wrong[0]
