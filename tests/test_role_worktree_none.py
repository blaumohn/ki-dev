"""Rolle mit ``worktree = "none"``: Schema, Startprüfung, Dispatch und
Launcher ohne Einbindung aus dem Lauf."""

import json
import sys
from copy import deepcopy
from dataclasses import replace

import pytest
from typer.testing import CliRunner

from ki_dev.adapter.executors import ContainerProcess
from ki_dev.adapter.executors import container as container_module
from ki_dev.adapter.executors.base import call_file_parent
from ki_dev.adapter.executors.container import PACKAGE_PROBE
from ki_dev.flow.contract import FlowError
from ki_dev.flow.model import load_flow, parse_flow, read_raw
from ki_dev.run_store import RunStore
from ki_dev.runner import cli
from ki_dev.runner.dispatch import Dispatch
from ki_dev.runner.handoff import Handoff
from ki_dev.runner.role_worktree import check_no_worktree_roles
from tests.container_probe import package_report, patch_container_run
from tests.executor_specs import LOCAL
from tests.test_agent_container import (
    _worktree,
    compose_files,
    mount_file,
)
from tests.test_agent_container import sandbox as sandbox
from tests.test_container_process import _result
from tests.test_runner_cli_package import profile
from tests.test_runner_cli_package import project as project

NONE_STATE = "implement.review"
WRITE_STATE = "implement"

# Protokolliert argv und Arbeitsordner je Aufruf; beantwortet die
# Paketprüfung mit der Fassung dieses Prozesses.
DOUBLE = """#!{python}
import json, os, sys
with open({log!r}, "a", encoding="utf-8") as log:
    log.write(json.dumps(sys.argv[1:]) + "\\n")
if sys.argv[-len({probe!r}):] == {probe!r}:
    print({report!r})
"""


def none_raw(beads="none", role="review"):
    raw = deepcopy(read_raw("implement"))
    raw["roles"][role] = {
        **raw["roles"][role], "worktree": "none", "beads": beads,
    }
    return raw


class RunInContainer:
    spec = LOCAL

    def __init__(self):
        self.parents = []

    def ask(self, request):
        self.parents.append(
            call_file_parent(request.process, request.workdir)
        )
        result = request.process(
            ["true"], stdin="", cwd=request.workdir,
        )
        assert result.exit_code == 0, result.error
        return "antwort"


@pytest.fixture
def run(tmp_path):
    """Lauf mit Launcher-Double, Referenz, Mount und Beads-Quelle."""
    main, worktree = _worktree(tmp_path)
    (worktree / "geheim.txt").write_text("geheim\n")
    reference = tmp_path / "referenz"
    reference.mkdir()
    launcher = tmp_path / "launcher-bin" / "agent-container"
    launcher.parent.mkdir()
    log = tmp_path / "launcher.log"
    launcher.write_text(DOUBLE.format(
        python=sys.executable, log=str(log),
        probe=list(PACKAGE_PROBE), report=package_report(),
    ))
    launcher.chmod(0o755)
    process = ContainerProcess(
        launcher, "x:1", references=(reference,), mounts=("web",),
        beads_source=main / ".beads",
    )
    store = RunStore(tmp_path / "runs", "r1")
    executor = RunInContainer()

    def dispatch(raw, state, operation):
        Dispatch(
            parse_flow(raw), {"review": executor, "worker": executor},
            lambda _h: "Auftrag", lambda _h, _a: ({}, "done"),
            worktree, store, process=process,
        )(Handoff(state, "b:1", {}, operation=operation))
        return calls(log)[-1]

    return dispatch, worktree, store, executor, log


def calls(log):
    return [json.loads(line) for line in log.read_text().splitlines()]


def option(argv, name):
    return argv[argv.index(name) + 1]


def test_none_role_gets_fresh_empty_workdir_without_run_mounts(run):
    dispatch, worktree, store, executor, log = run
    argv = dispatch(none_raw(), NONE_STATE, "op-00000001")
    workdir = store.run_dir / "empty-workdir" / "op-00000001-1"
    assert option(argv, "--empty-workdir") == str(workdir.resolve())
    for absent in ("--workdir", "--workdir-readonly", "--mount-ro",
                   "--mount", "--beads-source"):
        assert absent not in argv
    assert all(str(worktree) not in arg for arg in argv)
    assert all(
        option(call, "--empty-workdir") == str(workdir.resolve())
        for call in calls(log)
    )
    assert [p.name for p in workdir.iterdir()] == ["ki-dev-calls"]
    assert not (workdir / "geheim.txt").exists()


def test_two_none_handoffs_get_different_workdirs(run):
    dispatch, _, store, _, _ = run
    first = dispatch(none_raw(), NONE_STATE, "op-00000001")
    second = dispatch(none_raw(), NONE_STATE, "op-00000002")
    assert option(first, "--empty-workdir") != option(
        second, "--empty-workdir"
    )


def test_repeated_operation_gets_new_workdir(run):
    dispatch, _, store, _, _ = run
    first = dispatch(none_raw(), NONE_STATE, "op-00000003")
    marker = store.run_dir / "empty-workdir/op-00000003-1/rest.txt"
    marker.write_text("vom früheren Aufruf\n")
    again = dispatch(none_raw(), NONE_STATE, "op-00000003")
    assert option(first, "--empty-workdir").endswith("op-00000003-1")
    assert option(again, "--empty-workdir").endswith("op-00000003-2")
    assert marker.read_text() == "vom früheren Aufruf\n"


@pytest.mark.parametrize(("none_role", "state", "readonly"), [
    ("review", WRITE_STATE, False), ("worker", NONE_STATE, True),
])
def test_other_role_in_same_run_is_called_as_before(
    run, none_role, state, readonly,
):
    dispatch, worktree, _, _, _ = run
    none_state = WRITE_STATE if state == NONE_STATE else NONE_STATE
    raw = none_raw(role=none_role)
    dispatch(raw, none_state, "op-00000001")
    with_none = dispatch(raw, state, "op-00000002")
    before = dispatch(read_raw("implement"), state, "op-00000002")
    name = with_none.index("--name") + 1
    assert with_none[:name] + with_none[name + 1:] == (
        before[:name] + before[name + 1:]
    )
    assert option(with_none, "--workdir") == str(worktree)
    assert ("--workdir-readonly" in with_none) == readonly
    assert "--empty-workdir" not in with_none


def test_call_files_lie_in_call_workdir_without_git(run, monkeypatch):
    dispatch, _, store, executor, _ = run

    def no_git(*_args, **_kwargs):
        pytest.fail("Ordner ohne Worktree braucht keinen Git-Aufruf")

    monkeypatch.setattr(container_module, "run_command", no_git)
    dispatch(none_raw(), NONE_STATE, "op-00000001")
    workdir = store.run_dir / "empty-workdir" / "op-00000001-1"
    assert executor.parents == [workdir.resolve() / "ki-dev-calls"]
    assert executor.parents[0].is_dir()


@pytest.mark.parametrize("executor", ["claude", "codex"])
def test_start_rejects_none_role_without_container(
    tmp_path, project, monkeypatch, executor,
):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    path = profile(tmp_path, project)
    source = path.read_text()
    start = source.index("[review]\n")
    end = source.index("\n[", start)
    path.write_text(
        source[:start] + f'[review]\nexecutor = "{executor}"\n'
        'model = "m"\neffort = "low"\n'
        + source[end + 1:]
    )

    def forbidden(*_args, **_kwargs):
        pytest.fail("Abgewiesener Start darf keinen Launcher rufen")

    monkeypatch.setattr(cli, "start_container", forbidden)
    monkeypatch.setattr(cli, "executors", forbidden)
    monkeypatch.setattr(container_module, "run_cli_turn", forbidden)
    commands = cli.commands(parse_flow(none_raw()), tmp_path / "f.toml")
    result = CliRunner().invoke(commands, [
        "start", "x-1", "--profile", str(path),
        "--runs-dir", str(tmp_path / "runs"),
    ])
    assert result.exit_code == 2, result.output
    assert "review" in result.output
    assert "[container]" in result.output


@pytest.mark.parametrize(("executor", "container"), [
    ("mock", None), ("manual", None), ("claude", {}), ("codex", {}),
])
def test_start_check_allows_other_executor_or_container(
    executor, container,
):
    check_no_worktree_roles(
        parse_flow(none_raw()),
        {"review": {"executor": executor}, "worker": {"executor": "x"}},
        container,
    )


def test_start_check_names_role_without_container():
    with pytest.raises(ValueError, match="^review: worktree"):
        check_no_worktree_roles(
            parse_flow(none_raw()), {"review": {"executor": "codex"}},
            None,
        )


def test_none_role_requires_beads_none():
    with pytest.raises(FlowError) as error:
        parse_flow(none_raw(beads="read"))
    assert "roles.review.beads" in str(error.value)


def test_flow_with_none_role_loads():
    flow = parse_flow(none_raw())
    assert flow.roles["review"]["worktree"] == "none"
    assert load_flow("implement").roles["review"]["worktree"] == "read"


@pytest.mark.parametrize("case", [
    "workdir", "workdir-readonly", "mount", "mount-ro", "beads-source",
    "shell", "missing", "colon",
])
def test_launcher_rejects_invalid_empty_workdir(
    sandbox, tmp_path, case,
):
    empty = tmp_path / "leer"
    empty.mkdir()
    _, worktree = _worktree(tmp_path)
    other = tmp_path / "anderes"
    other.mkdir()
    colon = tmp_path / "a:b"
    colon.mkdir()
    before = {
        "workdir": ["--workdir", str(worktree)],
        "workdir-readonly": ["--workdir-readonly"],
        "mount": ["--mount", "devkit"],
        "mount-ro": ["--mount-ro", str(other)],
        "beads-source": ["--beads-source", str(other)],
    }.get(case, [])
    command = ["shell"] if case == "shell" else ["run", "true"]
    target = {"missing": tmp_path / "fehlt", "colon": colon}.get(
        case, empty
    )
    _, _, stderr = sandbox.run(
        *before, "--empty-workdir", str(target), *command, retcode=2,
    )
    expected = {
        "shell": "--empty-workdir gilt nur für run",
        "missing": "kein Verzeichnis",
        "colon": "nicht unterstützter Pfad für --empty-workdir",
    }.get(case, "--empty-workdir schließt --workdir")
    assert f"agent-container: {expected}" in stderr
    assert not (sandbox.log / "args").exists()


def test_real_launcher_starts_in_call_workdir_only(
    sandbox, tmp_path, monkeypatch,
):
    main, worktree = _worktree(tmp_path)
    reference = tmp_path / "referenz"
    reference.mkdir()
    empty = tmp_path / "runs/r1/empty-workdir/op-00000001-1"
    empty.mkdir(parents=True)

    def launch(argv, **kwargs):
        sandbox.run(*argv[1:])
        return _result()

    patch_container_run(monkeypatch, launch)
    process = replace(
        ContainerProcess(
            sandbox.repo / "scripts/agent-container", "agent:test",
            references=(reference,), mounts=("devkit",),
            beads_source=main / ".beads",
        ),
        empty_workdir=empty,
    )
    result = process(["true"], stdin="", cwd=worktree)
    assert result.exit_code == 0
    args = sandbox.logged("args")
    assert option(args, "-w") == str(empty.resolve())
    assert f"{empty.resolve()}:{empty.resolve()}" in args
    assert args[-1] == "true"
    for absent in (str(worktree), str(main), ".beads", str(reference),
                   "/references"):
        assert all(absent not in arg for arg in args), absent
    assert mount_file(sandbox, "devkit") not in compose_files(args)
