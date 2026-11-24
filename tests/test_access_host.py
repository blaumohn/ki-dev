"""access_profile = "host": Shell auf dem Host, nur ohne Container."""

from pathlib import Path

import pytest

from ki_dev.adapter.executors import (
    Access,
    ClaudeCliAdapter,
    CodexCliAdapter,
    Effort,
    TurnRequest,
)
from ki_dev.flow.model import parse_flow, read_raw
from ki_dev.run_store import RunStore
from ki_dev.runner.dispatch import Dispatch
from ki_dev.runner.handoff import Handoff
from ki_dev.runner.profile import ProfileError, load_profile
from tests.test_runner_profile import BASE
from tests.test_runner_role_access import Capture

HOST = BASE.replace(
    'access_profile = "write"', 'access_profile = "host"'
)


def _load(tmp_path, text):
    path = tmp_path / "profile.toml"
    path.write_text(text, encoding="utf-8")
    return load_profile(path)


def _turn_access(tmp_path, state, role):
    executor = Capture()
    dispatch = Dispatch(
        parse_flow(read_raw("implement")), {role: executor},
        lambda _h: "Auftrag", lambda _h, _answer: ({}, "done"),
        tmp_path, RunStore(tmp_path, "b"),
        access=Access(_load(tmp_path, HOST).access_profile),
    )
    dispatch(Handoff(state, "b:1", {}, operation="op"))
    return executor.access


@pytest.mark.parametrize(
    ("state", "role", "expected"),
    [
        ("implement", "worker", Access.HOST),
        ("implement.review", "review", Access.READ),
    ],
)
def test_host_applies_only_to_writing_roles(
    tmp_path, state, role, expected
):
    assert _turn_access(tmp_path, state, role) == expected


@pytest.mark.parametrize(
    ("adapter", "expected"),
    [
        (ClaudeCliAdapter, ["--permission-mode", "bypassPermissions"]),
        (CodexCliAdapter, ["-c", 'sandbox_mode="danger-full-access"']),
    ],
)
def test_host_cli_arguments(adapter, expected):
    argv = adapter().build_argv(TurnRequest(
        session_id="0199a1b2-0000-7000-8000-000000000000",
        message="Auftrag", model="m", effort=Effort.LOW,
        access=Access.HOST, workdir=Path("/tmp"),
    ))
    assert expected in [argv[i:i + 2] for i in range(len(argv))]


def test_host_with_container_is_rejected(tmp_path):
    with pytest.raises(ProfileError) as error:
        _load(tmp_path, HOST + "[container]\n")
    assert str(error.value) == (
        'container: bei access_profile "host" unzulässig'
    )


@pytest.mark.parametrize("value", ["read", "write"])
def test_container_stays_allowed_otherwise(tmp_path, value):
    text = BASE.replace('"write"', f'"{value}"') + "[container]\n"
    assert _load(tmp_path, text).container == {}
