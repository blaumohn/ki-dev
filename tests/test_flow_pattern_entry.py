"""Der deklarierte Mustereinstieg bestimmt die expandierten Namen."""

import copy

import pytest

from ki_dev.flow.model import (
    FlowError,
    parse_flow,
    read_raw,
    with_pattern_catalog,
)
from ki_dev.flow.pattern import expand


def test_entry_names_states_edges_and_origins():
    raw = {
        "pattern": {
            "example": {
                "entry": "start",
                "state": [
                    {"local": "start", "operation": [{"do": "turn"}]},
                    {
                        "local": "write",
                        "operation": [
                            {"do": "turn", "input": {"data": "start"}}
                        ],
                    },
                ],
                "transition": [
                    {
                        "source": "start",
                        "event": "done",
                        "target": "write",
                    },
                    {
                        "source": "write",
                        "event": "done",
                        "target": "start",
                    },
                ],
            }
        },
        "phase": [{"id": "phase", "use": "example"}],
    }
    result = expand(raw, "test")
    assert [state["id"] for state in result["state"]] == [
        "phase",
        "phase.write",
    ]
    assert result["state"][1]["operation"][0]["input"] == {
        "data": "phase"
    }
    assert [
        (edge["source"], edge["target"])
        for edge in result["transition"]
    ] == [("phase", "phase.write"), ("phase.write", "phase")]


@pytest.mark.parametrize("entry", ["missing", None])
def test_invalid_or_missing_entry_fails_loading(entry):
    raw = copy.deepcopy(with_pattern_catalog(read_raw("map")))
    if entry is None:
        del raw["pattern"]["review_core"]["entry"]
    else:
        raw["pattern"]["review_core"]["entry"] = entry
    with pytest.raises(
        FlowError, match=f"Muster write_review: entry.*{entry}"
    ):
        parse_flow(raw)


def test_transition_input_resolves_optional_and_global_origins():
    raw = {
        "pattern": {
            "example": {
                "entry": "start",
                "globals": ["external"],
                "state": [{"local": "start"}],
                "transition": [{
                    "source": "start",
                    "event": "done",
                    "target": "external",
                    "input": {
                        "local_data": {
                            "from": "start", "optional": True
                        },
                        "global_data": "external",
                    },
                }],
            },
        },
        "phase": [{"id": "phase", "use": "example"}],
    }
    edge = expand(raw, "test")["transition"][0]
    assert edge["target"] == "external"
    assert edge["input"] == {
        "local_data": {"from": "phase", "optional": True},
        "global_data": "external",
    }
