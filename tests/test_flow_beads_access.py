"""Ablaufdaten bestimmen die Beads-Einbindung des Containers."""

from dataclasses import replace
from pathlib import Path

import pytest

from ki_dev.adapter.executors.container import ContainerProcess
from ki_dev.flow import templates
from ki_dev.flow.model import FlowError, load_flow, parse_flow, read_raw
from ki_dev.runner import beads as beads_module
from ki_dev.runner.beads import BeadsMount
from tests.container_probe import patch_container_run
from tests.test_agent_container import _worktree


@pytest.mark.parametrize(
    "state", ["implement", "implement.review", "implement.correction"]
)
def test_implement_roles_get_disposable_beads_copy(tmp_path, state):
    main, worktree = _worktree(tmp_path)
    flow = load_flow("implement")
    mounts = BeadsMount(worktree, tmp_path / "runs/r")
    process = ContainerProcess(tmp_path / "launcher", "agent:test")
    with mounts.scope():
        selected = mounts.process(process, flow, state)
        source = selected.beads_source
        assert source.is_relative_to(mounts.run_dir)
        assert source != main / ".beads"
        args = selected._command(["true"], worktree, "probe", {})
        assert args[args.index("--beads-source") + 1] == str(source)
    assert not source.exists()


def _assert_templates_can_read_beads(flow):
    common = templates.text("turns", "common")
    for state in flow.states.values():
        for op in state.operations:
            if op.do != "turn" or op.template is None:
                continue
            template = templates.text(
                flow.templates, op.template, flow.root
            )
            template = template.replace("${common}", common)
            if "bd show" in template:
                access = flow.roles[op.role]["beads"]
                assert access in ("read", "write"), (
                    f"{flow.name}: Phase {state.id} verlangt bd show, "
                    f"beads={flow.roles[op.role]['beads']}"
                )


def test_all_role_templates_can_read_beads():
    for path in templates.SHIPPED.iterdir():
        if path.name.endswith(".toml"):
            _assert_templates_can_read_beads(load_flow(path.name[:-5]))


def test_missing_read_access_names_flow_and_phase():
    raw = read_raw("implement")
    raw["roles"]["worker"]["beads"] = "none"
    with pytest.raises(
        AssertionError, match="implement: Phase implement.*beads=none"
    ):
        _assert_templates_can_read_beads(parse_flow(raw))


@pytest.mark.parametrize("name", ["map", "graph", "materialize"])
@pytest.mark.parametrize("suffix", ["", ".correction"])
def test_bead_authoring_roles_can_write(name, suffix):
    flow = load_flow(name)
    state = flow.states[name + suffix]
    assert any(
        flow.roles[op.role]["beads"] == "write"
        for op in state.operations
    )


def test_materialize_review_sees_correction_in_same_scope(tmp_path):
    main, worktree = _worktree(tmp_path)
    flow = load_flow("materialize")
    mounts = BeadsMount(worktree, tmp_path / "run")
    process = ContainerProcess(tmp_path / "launcher", "agent:test")
    with mounts.scope():
        worker = mounts.process(
            process, flow, "materialize"
        ).beads_source
        assert worker == main / ".beads"
        (worker / "state").write_text("Entwurf")
        first = mounts.process(
            process, flow, "materialize.review"
        ).beads_source
        assert (first / "state").read_text() == "Entwurf"

        correction = mounts.process(
            process, flow, "materialize.correction"
        ).beads_source
        assert correction == worker
        (correction / "state").write_text("Korrektur")
        second = mounts.process(
            process, flow, "materialize.review"
        ).beads_source
        assert (second / "state").read_text() == "Korrektur"
        assert first != second
        assert first.is_relative_to(mounts.run_dir)
        assert second.is_relative_to(mounts.run_dir)
    assert list(mounts.run_dir.iterdir()) == []


def test_investigate_gets_fresh_isolated_copy(tmp_path):
    main, worktree = _worktree(tmp_path)
    original = main / ".beads/state"
    original.write_text("Original")
    flow = load_flow("investigate")
    mounts = BeadsMount(worktree, tmp_path / "runs/r")
    process = ContainerProcess(tmp_path / "launcher", "agent:test")
    with mounts.scope():
        selected = mounts.process(process, flow, "investigate")
        source = selected.beads_source
        assert source.is_relative_to(mounts.run_dir)
        assert (source / "state").read_text() == "Original"
        (source / "state").write_text("Änderung")
        args = selected._command(
            ["bd", "show", "x-1"], worktree, "probe", {}
        )
        assert args[args.index("--beads-source") + 1] == str(source)
        assert args[-4:] == ["run", "bd", "show", "x-1"]
        fresh = mounts.process(
            process, flow, "investigate"
        ).beads_source
        assert fresh != source
        assert (fresh / "state").read_text() == "Original"
        assert original.read_text() == "Original"
    assert not source.exists()
    assert list(mounts.run_dir.iterdir()) == []


def test_read_copy_is_removed_on_error(tmp_path):
    _, worktree = _worktree(tmp_path)
    mounts = BeadsMount(worktree, tmp_path / "run")
    with (
        pytest.raises(RuntimeError, match="Abbruch"), mounts.scope(),
    ):
        process = mounts.process(
            ContainerProcess(tmp_path / "launcher", "agent:test"),
            load_flow("investigate"),
            "investigate",
        )
        source = process.beads_source
        raise RuntimeError("Abbruch")
    assert not source.exists()


def test_partial_copy_removed_after_second_read_error(
    tmp_path, monkeypatch
):
    _, worktree = _worktree(tmp_path)
    flow = load_flow("materialize")
    mounts = BeadsMount(worktree, tmp_path / "run")
    process = ContainerProcess(tmp_path / "launcher", "agent:test")

    def fail_copy(_source, destination):
        (destination / "teilkopie").mkdir(parents=True)
        raise OSError("Kopieren fehlgeschlagen")

    with (
        pytest.raises(OSError, match="Kopieren fehlgeschlagen"),
        mounts.scope(),
    ):
        first = mounts.process(process, flow, "materialize.review")
        assert first.beads_source.is_dir()
        monkeypatch.setattr(beads_module, "copytree", fail_copy)
        mounts.process(process, flow, "materialize.review")
    assert list(mounts.run_dir.iterdir()) == []


def test_cleanup_error_is_noted_on_copy_error(tmp_path, monkeypatch):
    _, worktree = _worktree(tmp_path)
    flow = load_flow("investigate")
    mounts = BeadsMount(worktree, tmp_path / "run")
    process = ContainerProcess(tmp_path / "launcher", "agent:test")
    directories = []

    def fail_copy(_source, destination):
        destination.mkdir()
        raise OSError("Kopieren fehlgeschlagen")

    def fail_cleanup(directory):
        directories.append(directory)
        raise PermissionError("Zugriff verweigert")

    with (
        monkeypatch.context() as patch,
        pytest.raises(OSError, match="Kopieren fehlgeschlagen") as exc,
        mounts.scope(),
    ):
        patch.setattr(beads_module, "copytree", fail_copy)
        patch.setattr(
            beads_module.TemporaryDirectory, "cleanup", fail_cleanup
        )
        mounts.process(process, flow, "investigate")

    assert exc.value.__notes__ == [
        "Beads-Lesekopie nicht entfernt: Zugriff verweigert",
    ]
    directories[0].cleanup()


def test_write_binds_original(tmp_path):
    main, worktree = _worktree(tmp_path)
    raw = read_raw("investigate")
    raw["roles"]["worker"]["beads"] = "write"
    flow = parse_flow(raw)
    mounts = BeadsMount(worktree, tmp_path / "run")
    with mounts.scope():
        process = mounts.process(
            ContainerProcess(Path("launcher"), "agent:test"),
            flow, "investigate"
        )
        assert process.beads_source == main / ".beads"
        args = process._command(["true"], worktree, "probe", {})
        assert args[args.index("--beads-source") + 1] == str(
            main / ".beads"
        )
    assert not mounts.run_dir.exists()


def test_unknown_beads_access_names_flow_and_role():
    raw = read_raw("investigate")
    raw["roles"]["worker"]["beads"] = "rw"
    with pytest.raises(FlowError) as error:
        parse_flow(raw)
    for text in (
        "investigate.toml",
        "roles.worker.beads",
        "enum",
    ):
        assert text in str(error.value)


def test_omitted_role_access_is_rejected():
    raw = read_raw("investigate")
    del raw["roles"]["worker"]["beads"]
    with pytest.raises(FlowError, match="roles.worker: required"):
        parse_flow(raw)


def test_requested_beads_store_must_exist(tmp_path):
    main, worktree = _worktree(tmp_path)
    (main / ".beads").rename(main / "saved-beads")
    mounts = BeadsMount(worktree, tmp_path / "run")
    with (
        mounts.scope(),
        pytest.raises(ValueError, match=".beads fehlt"),
    ):
        mounts.process(
            ContainerProcess(Path("launcher"), "agent:test"),
            load_flow("investigate"),
            "investigate",
        )


@pytest.mark.parametrize("transport", ["codex-cli", "claude-cli"])
@pytest.mark.parametrize("schema", [None, {"type": "object"}])
def test_dispatch_passes_mount_to_actual_container_command(
    tmp_path,
    monkeypatch,
    transport,
    schema,
):
    from ki_dev.adapter.agent import AgentSession
    from ki_dev.adapter.executors import Effort, build_executor
    from ki_dev.adapter.executors.contract import TurnBudget
    from ki_dev.run_store import RunStore
    from ki_dev.runner.dispatch import Dispatch
    from ki_dev.runner.handoff import Handoff
    from tests.executor_specs import LOCAL
    from tests.test_container_process import _result

    _, worktree = _worktree(tmp_path)
    flow = load_flow("investigate")
    store = RunStore(tmp_path / "runs", "r")
    mounts = BeadsMount(worktree, store.run_dir)
    seen = []

    def run(argv, **kwargs):
        seen.append(argv)
        return _result(stdout="Antwort")

    def local_forbidden(*args, **kwargs):
        pytest.fail(
            "Containerwahl darf nicht auf lokale CLI zurückfallen"
        )

    class UnmeteredExecutor:
        answer_schema_cached = False

        def send_turn(self, request):
            return build_executor(
                transport,
                runner=local_forbidden,
            ).send_turn(replace(request, budget=None))

    patch_container_run(monkeypatch, run)
    agent = AgentSession(
        UnmeteredExecutor(),
        "12345678-1234-1234-1234-123456789abc",
        "model",
        Effort.LOW,
        TurnBudget(),
        spec=LOCAL,
    )
    dispatch = Dispatch(
        flow,
        {"worker": agent},
        lambda _h: "Auftrag",
        lambda _h, _answer: ({}, "done"),
        worktree,
        store,
        process=ContainerProcess(tmp_path / "launcher", "agent:test"),
        beads=mounts,
        output_schemas={"investigate": schema} if schema else {},
    )
    with mounts.scope():
        result = dispatch(
            Handoff(
                "investigate",
                "r:1",
                {},
                operation="op-1",
            )
        )
        assert result["event"] == "done"
        assert len(seen) == 2  # Sichtbarkeitsprobe und Agentenaufruf.
        command = seen[-1]
        source = Path(command[command.index("--beads-source") + 1])
        assert source.is_relative_to(store.run_dir)
        assert source.is_dir()
        assert command[command.index("run") + 1] in ("codex", "claude")
    assert not source.exists()


@pytest.mark.parametrize("waiting", [False, True])
def test_runner_removes_copy_after_drive(tmp_path, waiting):
    from ki_dev.adapter.contract import AnswerPending
    from ki_dev.flow_ops.review.model import ReviewModel
    from ki_dev.run_store import RunStore
    from ki_dev.runner.bound import BoundOperations
    from ki_dev.runner.dispatch import Dispatch
    from ki_dev.runner.package import PackageRunner
    from tests.executor_specs import LOCAL

    _, worktree = _worktree(tmp_path)
    flow = load_flow("investigate")
    store = RunStore(tmp_path / "runs", "r")
    mounts = BeadsMount(worktree, store.run_dir)
    sources = []

    class Inbox:
        spec = LOCAL

        def ask(self, request):
            source = request.process.beads_source
            if source is not None:
                sources.append(source)
                assert source.is_dir()
            if waiting:
                raise AnswerPending("Antwort fehlt")
            return "Antwort"

    dispatch = Dispatch(
        flow,
        {"worker": Inbox(), "review": Inbox()},
        lambda _h: "Auftrag",
        lambda h, _answer: (
            {}, "done" if h.state == "investigate" else "PASS"
        ),
        worktree,
        store,
        process=ContainerProcess(tmp_path / "launcher", "agent:test"),
        beads=mounts,
    )
    runner = PackageRunner(
        flow,
        BoundOperations({}, {}),
        store,
        model=ReviewModel,
        turns=dispatch,
        resources=mounts.scope,
    )
    expected = "awaiting_input" if waiting else "finished"
    assert runner.start({})["status"] == expected
    assert not sources[0].exists()
    if waiting:
        assert runner.resume()["status"] == expected
        assert len(sources) == 2
        assert sources[0] != sources[1]
        assert not sources[1].exists()
