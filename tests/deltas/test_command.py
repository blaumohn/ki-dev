from __future__ import annotations

import sys

import pytest

from ki_dev.deltas import (
    DeltaCommandError,
    DeltaCommandTimeout,
    run_command,
)


def _py(code: str) -> list[str]:
    return [sys.executable, "-c", code]


def test_success_keeps_stdout_and_exit_zero():
    out = run_command(_py("print('fertig')"))
    assert out.exit_code == 0
    assert out.stdout.strip() == "fertig"
    assert out.require_success().strip() == "fertig"


def test_nonzero_exit_is_captured_not_raised():
    out = run_command(
        _py("import sys; sys.stderr.write('kaputt'); sys.exit(2)")
    )
    assert out.exit_code == 2
    assert "kaputt" in out.stderr


def test_require_success_raises_on_nonzero():
    out = run_command(_py("import sys; sys.exit(3)"))
    with pytest.raises(DeltaCommandError) as info:
        out.require_success()
    assert "Exitstatus 3" in str(info.value)


def test_missing_binary_raises_error():
    with pytest.raises(DeltaCommandError) as info:
        run_command(["ki-dev-fehlt-9f3c", "--version"])
    assert "nicht auffindbar" in str(info.value)


def test_argv_is_recorded_on_output():
    argv = _py("pass")
    assert run_command(argv).argv == tuple(argv)


def test_timeout_is_its_own_error():
    with pytest.raises(DeltaCommandTimeout) as info:
        run_command(_py("import time; time.sleep(10)"), timeout_s=0.2)
    assert isinstance(info.value, DeltaCommandError)


@pytest.mark.parametrize("argv", [
    ["ki-dev-fehlt-9f3c", "--version"],
    _py("import sys; sys.exit(4)"),
])
def test_start_and_exit_failures_are_no_timeout(argv):
    with pytest.raises(DeltaCommandError) as info:
        run_command(argv).require_success()
    assert not isinstance(info.value, DeltaCommandTimeout)


def test_env_extends_process_environment():
    code = (
        "import os; "
        "print(os.environ['KI_DEV_PROBE'], 'PATH' in os.environ)"
    )
    out = run_command(_py(code), env={"KI_DEV_PROBE": "ja"})
    assert out.require_success().split() == ["ja", "True"]
