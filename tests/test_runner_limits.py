"""Grenzwerte als Daten des Laufs (ki-dev-ablauf-ige.6.4.1): beim
Start einmal gesetzt, im Datensatz gespeichert, im Modell lesbar."""

import math

import pytest

from ki_dev.flow.binding import BindingError
from ki_dev.flow.model import parse_flow
from ki_dev.fsm import Durable
from ki_dev.run_store import RunStore
from ki_dev.runner.bound import BoundOperations
from ki_dev.runner.events import check_conformance
from ki_dev.runner.limits import (
    EMPTY_FLOW_SCHEMA,
    ROLE_DEFAULTS,
    RUN_DEFAULTS,
    resolve,
)
from ki_dev.runner.package import PackageRunner
from ki_dev.runner.protocol import RUN_DOC, RunModel
from tests.package_fixtures import catalog, raw_flow, text_flow

DEFAULTS = {
    "run": {
        "max_steps": 1000,
        "max_agent_calls": 6,
        "max_fresh_tokens": 1_000_000,
        "max_claude_cost_usd": 3.0,
        "min_remaining_percent": 10.0,
        "process_retries": 3,
        "protocol_attempts": 3,
        "claude_quota_max_age_s": 1800,
        "unmeasured_quota": "run",
        "quota_wait_max_s": 0,
    },
    "role": {},
    "flow": {},
}
FLOW = {"rounds": 5}
FLOW_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {"rounds": {"type": "integer", "minimum": 1}},
}


def _resolve(given, roles=()):
    return resolve(given, roles, FLOW, FLOW_SCHEMA, phases=1)


def test_defaults_fill_every_part():
    assert _defaults(phases=1) == DEFAULTS
    limits = _resolve({}, ["worker", "review", "worker"])
    assert limits["role"] == {
        "review": ROLE_DEFAULTS,
        "worker": ROLE_DEFAULTS,
    }
    assert limits["flow"] == {"rounds": 5}


def _defaults(*, phases, given=None):
    return resolve(
        given or {}, (), {}, EMPTY_FLOW_SCHEMA, phases=phases
    )


@pytest.mark.parametrize(("phases", "calls"), [(1, 6), (2, 12)])
def test_call_limit_follows_phases_unless_given(phases, calls):
    assert _defaults(phases=phases)["run"]["max_agent_calls"] == calls
    given = {"run": {"max_agent_calls": 4}}
    limits = _defaults(phases=phases, given=given)
    assert limits["run"]["max_agent_calls"] == 4


def test_less_than_one_phase_is_a_programming_error():
    with pytest.raises(ValueError, match="phases"):
        _defaults(phases=0)


def test_given_values_replace_only_their_defaults():
    limits = _resolve(
        {
            "run": {"max_agent_calls": 2},
            "role": {"worker": {"max_context_tokens": 1000}},
            "flow": {"rounds": 1},
        },
        ["worker", "review"],
    )
    assert limits["run"] == {**RUN_DEFAULTS, "max_agent_calls": 2}
    assert limits["role"]["worker"] == {
        **ROLE_DEFAULTS,
        "max_context_tokens": 1000,
    }
    assert limits["role"]["review"] == ROLE_DEFAULTS
    assert limits["flow"] == {"rounds": 1}


@pytest.mark.parametrize(
    ("given", "path"),
    [
        ({"run": {"foo": 1}}, "limits.run.foo"),
        ({"foo": {}}, "limits.foo"),
        ({"role": {"other": {}}}, "limits.role.other"),
        ({"role": {"worker": {"foo": 1}}}, "limits.role.worker.foo"),
        ({"flow": {"foo": 1}}, "limits.flow.foo"),
    ],
)
def test_unknown_key_names_its_path(given, path):
    with pytest.raises(BindingError) as error:
        _resolve(given, ["worker"])
    assert str(error.value).startswith(f"{path}:")


def test_flow_key_without_default_is_known_from_the_schema():
    """Grenzen ohne Standardwert nennt nur das Schema des Pakets."""
    schema = {
        **FLOW_SCHEMA,
        "properties": {
            **FLOW_SCHEMA["properties"],
            "optional": {"type": "integer", "minimum": 1},
        },
    }
    limits = resolve({"flow": {"optional": 2}}, (), FLOW, schema,
                     phases=1)
    assert limits["flow"] == {"rounds": 5, "optional": 2}
    assert resolve({}, (), FLOW, schema, phases=1)["flow"] == FLOW


@pytest.mark.parametrize(
    ("given", "path"),
    [
        ({"run": {"max_agent_calls": 0}}, "limits.run.max_agent_calls"),
        (
            {"run": {"process_retries": 1.5}},
            "limits.run.process_retries",
        ),
        (
            {"run": {"max_fresh_tokens": True}},
            "limits.run.max_fresh_tokens",
        ),
        (
            {"run": {"max_claude_cost_usd": 0}},
            "limits.run.max_claude_cost_usd",
        ),
        (
            {"run": {"max_claude_cost_usd": math.inf}},
            "limits.run.max_claude_cost_usd",
        ),
        (
            {"run": {"min_remaining_percent": 100}},
            "limits.run.min_remaining_percent",
        ),
        (
            {"run": {"min_remaining_percent": math.nan}},
            "limits.run.min_remaining_percent",
        ),
        (
            {"role": {"worker": {"max_context_tokens": -1}}},
            "limits.role.worker.max_context_tokens",
        ),
        (
            {
                "role": {
                    "worker": {"max_usage_delta_percentage_points": 0}
                }
            },
            "limits.role.worker.max_usage_delta_percentage_points",
        ),
        ({"flow": {"rounds": 0}}, "limits.flow.rounds"),
        ({"run": []}, "limits.run"),
    ],
)
def test_invalid_value_names_path_not_value(given, path):
    with pytest.raises(BindingError) as error:
        _resolve(given, ["worker"])
    message = str(error.value)
    assert message.startswith(path)
    assert "1.5" not in message and "inf" not in message


def runner(tmp_path, flow=None, model=RunModel):
    flow = flow or text_flow()
    operations = BoundOperations(flow.bindings, catalog())
    return PackageRunner(
        flow,
        operations,
        RunStore(tmp_path, "limits"),
        model=model,
        flow_limits=FLOW,
        flow_limits_schema=FLOW_SCHEMA,
    )


def test_new_run_saves_default_limits(tmp_path):
    run = runner(tmp_path)
    run.start({"source": "x"})
    record = run.store.load_record()
    assert record["limits"] == {**DEFAULTS, "flow": {"rounds": 5}}


def test_given_limits_are_saved_and_resumed(tmp_path):
    run = runner(tmp_path)
    run.start({"source": "x"}, limits={"run": {"max_agent_calls": 2}})
    expected = {
        **DEFAULTS,
        "run": {**RUN_DEFAULTS, "max_agent_calls": 2},
        "flow": {"rounds": 5},
    }
    assert run.store.load_record()["limits"] == expected
    again = runner(tmp_path)
    again.resume()
    assert again.model.limits == expected


def test_unknown_limit_fails_before_the_run(tmp_path):
    run = runner(tmp_path)
    with pytest.raises(BindingError, match=r"^limits\.run\.foo:"):
        run.start({"source": "x"}, limits={"run": {"foo": 1}})
    assert run.store.load_record() is None


def test_roles_of_the_flow_get_role_limits(tmp_path):
    raw = raw_flow()
    raw["roles"] = {"writer": {"beads": "none", "worktree": "write"}}
    steps = raw["pattern"]["produce_check"]["state"]
    steps[0]["operation"][0]["role"] = "writer"
    run = runner(tmp_path, parse_flow(raw))
    run.start({"source": "x"})
    limits = run.store.load_record()["limits"]
    assert limits["role"] == {"writer": ROLE_DEFAULTS}


class CallsModel(RunModel):
    def many_calls(self) -> bool:
        return self.limits["run"]["max_agent_calls"] > 2


def _guarded_flow(guard="many_calls"):
    """Die Prüfung nimmt PASS nur, wenn der Wächter gilt (hier: er
    liest aus den Grenzwerten mehr als zwei Aufrufe)."""
    raw = raw_flow()
    raw["vocabulary"]["guards"] = [guard]
    edges = raw["pattern"]["produce_check"]["transition"]
    passed = next(e for e in edges if e["event"] == "PASS")
    passed["cond"] = [guard]
    edges.append(
        {
            "source": "check",
            "event": "PASS",
            "target": "rejected",
            "cond": [f"!{guard}"],
        }
    )
    return parse_flow(raw)


@pytest.mark.parametrize(
    ("limits", "state"),
    [(None, "accepted"), ({"run": {"max_agent_calls": 2}}, "rejected")],
)
def test_guard_reads_limits(tmp_path, limits, state):
    run = runner(tmp_path, _guarded_flow(), CallsModel)
    assert run.start({"source": "x"}, limits=limits)["state"] == state


MEASURED = {
    "role": "review",
    "context": 40_000,
    "quota_left": 50.0,
    "quota_delta": 1.0,
    "calls": 1,
    "tokens": 1000,
    "cost_usd": 0.1,
    "gaps": [],
}


def _prepared(tmp_path):
    run = runner(tmp_path)
    flow = run.flow
    run.data = {"source": "x"}
    limits = resolve(
        {}, ("review",), run.flow_limits, run.flow_limits_schema,
        phases=run.phases,
    )
    run.model = RunModel(data=run.data, limits=limits)
    run.machine = Durable(run.chart, run.model, None)
    run.revision = run.line = run.attempts = 0
    run.path = []
    run.store.initialize({"package": flow.name, "digest": run.digest})
    run._send(
        "hold",
        operation={
            "id": "op-00000042",
            "kind": "transform",
            "repeatable": True,
            "attempt": None,
        },
    )
    return run


@pytest.mark.parametrize(
    ("change", "text"),
    [
        (
            {"quota_left": 8.0},
            "Kontingentreserve unterschritten für review: 8 % < 10 %",
        ),
        ({"quota_delta": 20.0}, "Prozentpunkte >= Budget 20"),
        ({"calls": 6}, "Aufrufgrenze erreicht: 6"),
        ({"tokens": 1_000_000}, "Token-Grenze erreicht: 1000000"),
        ({"cost_usd": 3.0}, "Claude-Kostengrenze erreicht: 3 USD"),
        ({"gaps": ["Messung fehlt"]}, "Messung fehlt"),
    ],
)
def test_measurement_at_a_limit_stops_the_run(tmp_path, change, text):
    run = _prepared(tmp_path)
    run._send("measured", measurement={**MEASURED, **change})
    assert run.status == "stopped"
    assert text in run.model.halt_reason
    assert run.model.pending["id"] == "op-00000042"
    rows = run.store.load_events()
    assert any(
        (r["state"], r["event"], r["cond"], r["target"])
        == ("running", "measured", ["!within_limits"], "stopped")
        and r["actions"] == ["note_stop"]
        for r in rows
    ), rows[-1]
    assert check_conformance(run.flow, rows, RUN_DOC) == []


def test_all_reasons_are_joined(tmp_path):
    run = _prepared(tmp_path)
    run._send(
        "measured",
        measurement={**MEASURED, "context": 85_000, "quota_left": 8.0},
    )
    assert run.model.halt_reason == (
        "Kontextgrenze erreicht für review: gemessen 85000 >= Grenze "
        "80000 (Profil: limits.role.review.max_context_tokens = "
        "80000); "
        "Kontingentreserve unterschritten für review: 8 % < 10 % "
        "(Profil: limits.run.min_remaining_percent = 10)"
    )


def test_measurement_under_all_limits_does_not_stop(tmp_path):
    run = _prepared(tmp_path)
    run._send("measured", measurement=MEASURED)
    assert run.status == "running"
    assert run.model.halt_reason is None
    rows = run.store.load_events()
    assert not any("within_limits" in str(r) for r in rows)


def test_unmeasured_fields_are_no_reason(tmp_path):
    run = _prepared(tmp_path)
    measured = dict.fromkeys(MEASURED, None)
    run._send(
        "measured", measurement={**measured, "role": "r", "gaps": []}
    )
    assert run.status == "running"


def test_resume_continues_at_the_same_state(tmp_path):
    run = _prepared(tmp_path)
    run._send("measured", measurement={**MEASURED, "context": 85_000})
    run._save()
    again = runner(tmp_path)
    again._load()
    assert again.status == "context_paused"
    assert again.model.halt_reason.startswith("Kontextgrenze")
    result = again.resume()
    assert result["status"] == "finished"
    assert result["reason"] is None


def test_stopped_resume_keeps_operation_prepared(tmp_path):
    run = _prepared(tmp_path)
    run._send("measured", measurement={**MEASURED, "quota_left": 8.0})
    run._send("resume")
    assert run.status == "running"
    assert "prepared" in run.machine.configuration
    assert run.model.halt_reason is None


def test_measurement_payload_is_validated(tmp_path):
    run = _prepared(tmp_path)
    with pytest.raises(BindingError):
        run._send("measured", measurement={"role": "r", "foo": 1})
