"""Leserechte einer Übergabe bis zu den Container-Mounts prüfen."""

from dataclasses import replace

import pytest

from ki_dev.adapter.executors import ContainerProcess
from ki_dev.adapter.executors import container as container_module
from ki_dev.adapter.executors.contract import Access
from ki_dev.flow.model import parse_flow, read_raw
from ki_dev.run_store import RunStore
from ki_dev.runner.dispatch import Dispatch
from ki_dev.runner.handoff import Handoff
from tests.executor_specs import LOCAL
from tests.test_agent_container import _worktree
from tests.test_agent_container import sandbox as sandbox
from tests.test_container_process import _result


class RunInContainer:
    spec = LOCAL

    def ask(self, request):
        result = request.process(
            ["git", "diff"], stdin="", cwd=request.workdir,
        )
        assert result.exit_code == 0
        return "antwort"


def mounts(sandbox):
    args = sandbox.logged("args")
    return {args[i + 1] for i, arg in enumerate(args) if arg == "-v"}


@pytest.mark.parametrize("main_checkout", [False, True])
@pytest.mark.parametrize("profile", [None, Access.READ])
def test_dispatch_mounts_each_role_with_effective_access(
    sandbox, tmp_path, monkeypatch, main_checkout, profile,
):
    main, worktree = _worktree(tmp_path)
    cwd = main if main_checkout else worktree
    git_common = main / ".git"
    git_dir = git_common if main_checkout else (
        git_common / "worktrees/bau"
    )
    calls = []

    def launch(argv, **kwargs):
        calls.append(argv)
        sandbox.run(*argv[1:])
        return _result()

    monkeypatch.setattr(container_module, "run_cli_turn", launch)
    process = ContainerProcess(
        sandbox.repo / "scripts/agent-container", "agent:test"
    )
    executor = RunInContainer()
    dispatch = Dispatch(
        parse_flow(read_raw("implement")),
        {"review": executor, "worker": executor},
        lambda _h: "Auftrag", lambda _h, _a: ({}, "done"),
        cwd, RunStore(tmp_path / "runs", "b"),
        access=profile, process=process,
    )
    for state in ("implement.review", "implement"):
        dispatch(Handoff(state, "b:1", {}, operation="op"))
        readonly = state == "implement.review" or profile == Access.READ
        suffix = ":ro" if readonly else ""
        actual = mounts(sandbox)
        assert f"{cwd}:{cwd}{suffix}" in actual
        assert f"{git_common}:{git_common}{suffix}" in actual
        call_files = git_dir / "ki-dev-calls"
        if readonly:
            assert call_files.is_dir()
            assert f"{call_files}:{call_files}" in actual
            assert f"{cwd}:{cwd}" not in actual
            assert f"{git_common}:{git_common}" not in actual
            args = sandbox.logged("args")
            targets = [
                args[i + 1].split(":")[1]
                for i, arg in enumerate(args) if arg == "-v"
            ]
            assert len(targets) == len(set(targets))
        else:
            assert f"{call_files}:{call_files}" not in actual
        assert all(
            ("--workdir-readonly" in argv) == readonly
            for argv in calls[-2:]
        )
    assert not process.worktree_readonly


@pytest.mark.parametrize("args", [
    ["run", "true"], ["shell"], ["mounts"],
])
def test_readonly_option_requires_workdir_and_run(
    sandbox, args,
):
    _, _, stderr = sandbox.run(
        "--workdir-readonly", *args, retcode=2,
    )
    assert "benötigt --workdir und run" in stderr
    assert not (sandbox.log / "args").exists()


@pytest.mark.parametrize("command", ["shell", "mounts"])
def test_readonly_workdir_refuses_other_commands(
    sandbox, tmp_path, command,
):
    _, worktree = _worktree(tmp_path)
    _, _, stderr = sandbox.run(
        "--workdir", str(worktree), "--workdir-readonly",
        command, retcode=2,
    )
    assert "benötigt --workdir und run" in stderr
    assert not (sandbox.log / "args").exists()


def test_readonly_worktree_preserves_explicit_beads_source(
    sandbox, tmp_path,
):
    main, worktree = _worktree(tmp_path)
    source = tmp_path / "beads-copy"
    source.mkdir()
    process = replace(
        ContainerProcess(
            sandbox.repo / "scripts/agent-container", "agent:test"
        ),
        worktree_readonly=True, beads_source=source,
    )
    sandbox.run(*process._command(
        ["true"], worktree, "test-read", {},
    )[1:])
    assert f"{source}:{main}/.beads" in mounts(sandbox)
    assert f"{worktree}:{worktree}:ro" in mounts(sandbox)
