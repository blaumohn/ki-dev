"""Eigene Rollen und Rechte sind unabhängig von Review-Mustern."""

import pytest

from ki_dev.adapter.executors.container import ContainerProcess
from ki_dev.flow.model import FlowError, parse_flow, read_raw
from ki_dev.runner.beads import BeadsMount
from tests.test_agent_container import _worktree


@pytest.fixture
def raw_flow(tmp_path):
    templates = tmp_path / "templates/collaboration"
    templates.mkdir(parents=True)
    for name in ("draft", "research"):
        (templates / f"{name}.txt").write_text("Auftrag")
    return {
        "name": "collaboration",
        "roles": {
            "author": {"beads": "write", "worktree": "write"},
            "researcher": {"beads": "read", "worktree": "read"},
        },
        "vocabulary": {"kinds": ["task", "final"]},
        "state": {
            "draft": {
                "kind": "task",
                "operation": [
                    {
                        "do": "turn",
                        "template": "draft",
                        "role": "author",
                    }
                ],
            },
            "research": {
                "kind": "task",
                "operation": [
                    {
                        "do": "turn",
                        "template": "research",
                        "role": "researcher",
                    }
                ],
            },
            "finished": {"kind": "final"},
        },
        "statechart": {
            "states": {
                "draft": {
                    "initial": True,
                    "transitions": [
                        {"event": "done", "target": "research"}
                    ],
                },
                "research": {
                    "transitions": [
                        {"event": "done", "target": "finished"}
                    ],
                },
                "finished": {"final": True},
            },
        },
    }


def test_peer_roles_select_their_beads_access(raw_flow, tmp_path):
    flow = parse_flow(raw_flow, tmp_path)
    main, worktree = _worktree(tmp_path)
    mounts = BeadsMount(worktree, tmp_path / "run")
    process = ContainerProcess(tmp_path / "launcher", "agent:test")
    with mounts.scope():
        assert (
            mounts.process(process, flow, "draft").beads_source
            == main / ".beads"
        )
        copy = mounts.process(process, flow, "research").beads_source
        assert copy.is_relative_to(mounts.run_dir)
        assert copy != main / ".beads"
    assert not copy.exists()


def test_role_with_none_needs_no_beads_store(raw_flow, tmp_path):
    raw_flow["roles"]["author"]["beads"] = "none"
    mounts = BeadsMount(tmp_path, tmp_path / "run")
    process = ContainerProcess(
        tmp_path / "launcher", "agent:test", beads_source=tmp_path
    )
    assert (
        mounts.process(
            process, parse_flow(raw_flow, tmp_path), "draft"
        ).beads_source
        is None
    )


def test_unknown_direct_role_names_flow_phase_and_role(
    raw_flow, tmp_path
):
    del raw_flow["roles"]["researcher"]
    with pytest.raises(FlowError) as error:
        parse_flow(raw_flow, tmp_path)
    for text in ("collaboration.toml", "Phase research", "researcher"):
        assert text in str(error.value)


def test_unknown_phase_role_names_flow_phase_and_role():
    raw = read_raw("implement")
    raw["phase"][0]["role"]["write"] = "undefined"
    with pytest.raises(FlowError) as error:
        parse_flow(raw)
    for text in ("implement.toml", "Phase implement", "undefined"):
        assert text in str(error.value)


@pytest.mark.parametrize(
    "role", [{}, {"beads": None}, {"beads": "rw"}, {"beads": 7},
             {"beads": "read"},
             {"beads": "read", "worktree": None},
             {"beads": "read", "worktree": "none"}]
)
def test_invalid_role_access_is_rejected(raw_flow, role, tmp_path):
    raw_flow["roles"]["author"] = role
    with pytest.raises(FlowError, match="roles.author"):
        parse_flow(raw_flow, tmp_path)


def test_legacy_phase_access_is_rejected():
    raw = read_raw("implement")
    raw["phase"][0]["beads"] = {"write": "write"}
    with pytest.raises(
        FlowError, match="phase.0: additionalProperties"
    ):
        parse_flow(raw)


def test_statechart_flow_keeps_pass_effect(raw_flow, tmp_path):
    raw_flow["finding_class"] = {
        "fix": {"verdict": "CHANGES", "text": "t", "effect": "e"}
    }
    raw_flow["priority"] = ["fix"]
    raw_flow["pass_effect"] = "weiter"
    flow = parse_flow(raw_flow, tmp_path)
    assert flow.pass_effect == "weiter"
    assert flow.finding_classes["fix"].effect == "e"
    del raw_flow["pass_effect"]
    with pytest.raises(
        FlowError, match="pass_effect: dependentRequired"
    ):
        parse_flow(raw_flow, tmp_path)
