"""Arbeitsbaumrechte aus Rolle und Profil."""

import pytest

from ki_dev.adapter.executors.contract import Access
from ki_dev.flow.model import parse_flow, read_raw
from ki_dev.run_store import RunStore
from ki_dev.runner.dispatch import Dispatch
from ki_dev.runner.handoff import Handoff
from tests.executor_specs import LOCAL


class Capture:
    spec = LOCAL

    def ask(self, request):
        self.access = request.access
        return "antwort"


@pytest.mark.parametrize(
    ("state", "role_access", "profile", "expected"),
    [
        ("implement", "read", Access.WRITE, Access.READ),
        ("implement.correction", "read", Access.WRITE, Access.READ),
        ("implement.review", "write", Access.WRITE, Access.WRITE),
        ("implement", "write", Access.WRITE, Access.WRITE),
        ("implement", "write", Access.READ, Access.READ),
        ("implement", "write", None, Access.WRITE),
    ],
)
def test_dispatch_enforces_role_and_profile(
    tmp_path, state, role_access, profile, expected
):
    raw = read_raw("implement")
    role = "review" if state == "implement.review" else "worker"
    raw["roles"][role]["worktree"] = role_access
    executor = Capture()
    dispatch = Dispatch(
        parse_flow(raw), {role: executor}, lambda _h: "Auftrag",
        lambda _h, _answer: ({}, "done"), tmp_path,
        RunStore(tmp_path, "b"),
        access=profile,
    )
    dispatch(Handoff(state, "b:1", {}, operation="op"))
    assert executor.access == expected
