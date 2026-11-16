"""Strukturelle Eigenschaften der Abläufe aus gemeinsamen Mustern."""

import pytest

from ki_dev.flow.contract import Flow, State, Transition, Vocabulary
from ki_dev.flow.model import load_flow


@pytest.fixture(params=("implement", "map", "investigate"))
def flow(request):
    return load_flow(request.param)


def test_every_state_is_reachable(flow):
    _assert_all_states_reachable(flow)


def _assert_all_states_reachable(flow: Flow) -> None:
    reached = {flow.start}
    pending = [flow.start]
    while pending:
        state = pending.pop()
        fresh = {
            edge.target for edge in flow.outgoing(state)
        } - reached
        reached.update(fresh)
        pending.extend(fresh)
    unreachable = set(flow.states) - reached
    assert not unreachable, (
        f"{flow.name}: unerreichbare Zustände: {sorted(unreachable)}"
    )


def test_every_non_final_state_has_an_exit(flow):
    for state in set(flow.states) - set(flow.final):
        assert flow.outgoing(state), (
            f"{flow.name}: {state} hat keinen Ausgang"
        )


def test_final_states_have_no_exits(flow):
    for state in flow.final:
        assert not flow.outgoing(state), (
            f"{flow.name}: Endzustand {state} hat einen Ausgang"
        )


def test_unreachable_state_fails_the_reachability_property():
    flow = Flow(
        name="unreachable",
        start="work",
        final=("finished",),
        vocabulary=Vocabulary(
            kinds=("work", "final"), events=("done",)
        ),
        states={
            "work": State("work", "work"),
            "isolated": State("isolated", "work"),
            "finished": State("finished", "final"),
        },
        transitions=(
            Transition("work", "done", "finished"),
            Transition("isolated", "done", "finished"),
        ),
        finding_classes={},
        priority=(),
    )
    with pytest.raises(
        AssertionError,
        match="unerreichbare Zustände: \\['isolated'\\]",
    ):
        _assert_all_states_reachable(flow)
