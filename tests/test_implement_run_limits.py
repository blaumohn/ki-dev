"""Gerüstgrenzen und alte Ablaufgrenzen beeinflussen sich nicht."""

import pytest

from ki_dev.flow_ops.implement.machine import (
    Limits,
    MachineState,
    Phase,
    ProcessError,
    RunState,
)
from ki_dev.flow_ops.implement.run_machine import RunMachine
from ki_dev.runner.protocol import ProcessError as ExecutorError
from ki_dev.runner.protocol import (
    ProtocolError as ExecutorProtocolError,
)
from ki_dev.runner.protocol import RunModel


@pytest.mark.parametrize("limit", [1, 2, 5])
@pytest.mark.parametrize("event,error,counter,field", [
    ("process_error", ExecutorError,
     "process_retry", "process_retries"),
    ("protocol_error",
     lambda reason: ExecutorProtocolError(reason, "answer.json"),
     "protocol_attempt", "protocol_attempts"),
])
def test_technical_retries_use_configured_limits_after_reload(
    limit, event, error, counter, field,
):
    limits = Limits(**{field: limit})
    machine = RunMachine(limits=limits)
    machine.send("hold", operation={
        "id": "op-1", "kind": "work", "repeatable": False,
    })
    for number in range(limit):
        machine = RunMachine(
            machine.record, machine.pending,
            MachineState(Phase.START), limits=limits,
        )
        machine.send("start")
        machine.send(f"run.{event}", error=error("exit"))
        assert machine.halted == (number == limit - 1)
    assert machine.status == "stopped"
    assert machine.pending[counter] == limit


def test_flow_error_after_failed_uses_flow_counter_without_operation():
    state = MachineState(Phase.WORKER_STEP_PREPARE)
    limits = Limits(process_retries=1)
    machine = RunMachine(
        {"state": ["lauf", "operation", "idle", "halt", "running"],
         "history": {}},
        state=state, limits=limits,
    )
    machine.send("failed")
    result = machine.advance(
        RunState("r-1", 0, state, limits), ProcessError("exit")
    )
    assert result.state.counters.process_retry == 1
    assert not machine.halted
    assert machine.pending is None


@pytest.mark.parametrize("name", [
    "process_retries", "protocol_attempts",
])
@pytest.mark.parametrize("limits", [{}, {"run": {}}])
def test_missing_retry_limit_is_a_configuration_error(name, limits):
    model = RunModel(limits=limits)
    model.hold_operation({})
    guard = (
        model.process_retries_left if name == "process_retries"
        else model.protocol_attempts_left
    )
    with pytest.raises(ValueError, match=rf"limits\.run\.{name} fehlt"):
        guard()
