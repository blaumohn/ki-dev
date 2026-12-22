"""Vorlauf mit höchstens ``parallel`` gleichzeitigen Prüfungen:
Reihenfolge, Höchstzahl, Korrekturen und Fehlerfälle."""

import json
import sys
import threading
from pathlib import Path

import pytest

from ki_dev.ops.checks.preflight import progress_line, run_preflight
from ki_dev.ops.checks.preflight_config import (
    CommandResult,
    CommandSpec,
    PreflightConfig,
)

WAIT_S = 10


def _spec(name, **fields):
    return CommandSpec(name, ("prog", name), 7.0, **fields)


def _result(spec, status="pass"):
    return CommandResult(
        spec.name, spec.argv, status, 0 if status == "pass" else 1,
        status, False, added=spec.added,
    )


class Recorder:
    """Runner, der Starts, Enden und gleichzeitig aktive Aufrufe
    unter einem Lock zählt; ``hold`` nennt je Prüfung, worauf sie vor
    dem Ende wartet, ``status`` ihr Ergebnis."""

    def __init__(self, hold=None, status=None):
        self.lock = threading.Lock()
        self.events = []
        self.threads = set()
        self.active = 0
        self.peak = 0
        self.ended = {}
        self.hold = hold or {}
        self.status = status or {}

    def __call__(self, _root, spec):
        with self.lock:
            self.active += 1
            self.peak = max(self.peak, self.active)
            self.events.append(("start", spec.name))
            self.threads.add(threading.current_thread())
            done = self.ended.setdefault(spec.name, threading.Event())
        try:
            wait = self.hold.get(spec.name)
            if wait is not None:
                assert wait(), f"{spec.name}: Wartezeit abgelaufen"
            return _result(spec, self.status.get(spec.name, "pass"))
        finally:
            with self.lock:
                self.active -= 1
                self.events.append(("end", spec.name))
            done.set()

    def ends_after(self, name):
        """Wartebedingung: bis ``name`` geendet hat."""
        def wait():
            with self.lock:
                done = self.ended.setdefault(name, threading.Event())
            return done.wait(WAIT_S)
        return wait

    def names(self, kind):
        return [name for event, name in self.events if event == kind]


def _barrier_hold(barrier):
    def wait():
        barrier.wait(WAIT_S)
        return True
    return wait


def _run(tmp_path, checks, runner, parallel, corrections=(), **kw):
    return run_preflight(
        PreflightConfig(tuple(corrections), tuple(checks)), tmp_path,
        parallel=parallel, command_runner=runner, **kw,
    )


def test_parallel_one_runs_one_after_another_in_caller(tmp_path):
    runner = Recorder()
    checks = [_spec("a"), _spec("b"), _spec("c")]
    report = _run(tmp_path, checks, runner, 1)
    assert runner.events == [
        ("start", "a"), ("end", "a"), ("start", "b"), ("end", "b"),
        ("start", "c"), ("end", "c"),
    ]
    assert runner.threads == {threading.current_thread()}
    assert report.valid


def test_at_most_parallel_checks_run_at_once(tmp_path):
    barrier = threading.Barrier(2)
    hold = {"a": _barrier_hold(barrier), "b": _barrier_hold(barrier)}
    runner = Recorder(hold)
    checks = [_spec("a"), _spec("b"), _spec("c")]
    report = _run(tmp_path, checks, runner, 2)
    assert runner.peak == 2
    assert sorted(runner.names("start")) == ["a", "b", "c"]
    assert report.valid


def test_results_keep_configuration_order(tmp_path):
    runner = Recorder()
    runner.hold = {"a": runner.ends_after("b")}
    report = _run(tmp_path, [_spec("a"), _spec("b")], runner, 2)
    assert runner.names("end") == ["b", "a"]
    assert [item.name for item in report.commands] == ["a", "b"]
    artifact = json.loads((tmp_path / report.artifact).read_text())
    assert [item["name"] for item in artifact["commands"]] == [
        "a", "b",
    ]


def test_corrections_run_serially_before_all_checks(tmp_path):
    runner = Recorder()
    corrections = [_spec("fmt"), _spec("fix")]
    checks = [_spec("a"), _spec("b")]
    report = _run(tmp_path, checks, runner, 2, corrections)
    assert runner.events[:4] == [
        ("start", "fmt"), ("end", "fmt"), ("start", "fix"),
        ("end", "fix"),
    ]
    assert sorted(runner.names("start")[2:]) == ["a", "b"]
    assert [item.name for item in report.commands] == [
        "fmt", "fix", "a", "b",
    ]


def test_failed_correction_starts_no_check(tmp_path):
    runner = Recorder(status={"fmt": "fail"})
    corrections = [_spec("fmt"), _spec("fix")]
    report = _run(
        tmp_path, [_spec("a"), _spec("b")], runner, 2, corrections
    )
    assert runner.names("start") == ["fmt"]
    assert not report.valid
    assert [item.status for item in report.commands] == [
        "fail", "omitted", "omitted", "omitted",
    ]


def test_held_checks_do_not_start_nor_take_a_place(tmp_path):
    barrier = threading.Barrier(2)
    hold = {"a": _barrier_hold(barrier), "b": _barrier_hold(barrier)}
    runner = Recorder(hold)
    checks = [
        _spec("suite", stage="final"),
        _spec("lint", skip_reason="nur Doku"),
        _spec("a"),
        _spec("b"),
    ]
    report = _run(tmp_path, checks, runner, 2)
    assert sorted(runner.names("start")) == ["a", "b"]
    assert [item.status for item in report.commands] == [
        "deferred", "skipped", "pass", "pass",
    ]


def test_progress_line_appears_whole_at_actual_start(tmp_path):
    lines = []
    seen = {}
    runner = Recorder()

    def check(root, spec):
        seen[spec.name] = progress_line(spec) in lines
        return runner(root, spec)

    runner.hold = {"a": runner.ends_after("b")}
    checks = [_spec("a"), _spec("b"), _spec("suite", stage="final")]
    run_preflight(
        PreflightConfig((), tuple(checks)), tmp_path, lines.append,
        parallel=2, command_runner=check,
    )
    assert seen == {"a": True, "b": True}
    assert sorted(lines) == sorted(
        progress_line(spec) for spec in checks[:2]
    )


def test_one_failing_of_two_concurrent_checks_invalidates(tmp_path):
    barrier = threading.Barrier(2)
    hold = {"a": _barrier_hold(barrier), "b": _barrier_hold(barrier)}
    runner = Recorder(hold, status={"a": "fail"})
    report = _run(tmp_path, [_spec("a"), _spec("b")], runner, 2)
    assert not report.valid
    assert [(item.name, item.status) for item in report.commands] == [
        ("a", "fail"), ("b", "pass"),
    ]


@pytest.mark.parametrize("parallel", [1, 2])
def test_unexpected_exception_of_a_check_passes_through(
    tmp_path, parallel
):
    boom = RuntimeError("Runner kaputt")

    def check(_root, spec):
        if spec.name == "b":
            raise boom
        return _result(spec)

    with pytest.raises(RuntimeError) as caught:
        _run(tmp_path, [_spec("a"), _spec("b")], check, parallel)
    assert caught.value is boom


WAITING_SCRIPT = (
    "import pathlib, sys, time\n"
    "pathlib.Path(sys.argv[1]).touch()\n"
    "while not pathlib.Path(sys.argv[2]).exists():\n"
    "    time.sleep(0.01)\n"
)


def _waiting_check(tmp_path, mine, other, timeout_s):
    """Echter Prüfprozess aus einem Skript in ``tmp_path``: legt
    seine Marke an und wartet auf die des anderen."""
    script = tmp_path / f"{mine}.py"
    script.write_text(WAITING_SCRIPT)
    argv = (
        sys.executable, str(script),
        str(tmp_path / f"{mine}.marke"),
        str(tmp_path / f"{other}.marke"),
    )
    return CommandSpec(mine, argv, timeout_s)


def _real_run(tmp_path: Path, parallel, first_timeout_s):
    checks = (
        _waiting_check(tmp_path, "eins", "zwei", first_timeout_s),
        _waiting_check(tmp_path, "zwei", "eins", WAIT_S),
    )
    return run_preflight(
        PreflightConfig((), checks), tmp_path, parallel=parallel
    )


def test_real_waiting_checks_pass_with_parallel_two(tmp_path):
    report = _real_run(tmp_path, 2, WAIT_S)
    assert [item.status for item in report.commands] == [
        "pass", "pass",
    ]
    assert report.valid


def test_real_waiting_checks_time_out_with_parallel_one(tmp_path):
    report = _real_run(tmp_path, 1, 1.5)
    first, second = report.commands
    assert (first.status, first.bounded_detail) == (
        "fail", "Timeout nach 1.5 s",
    )
    assert second.status == "pass"
    assert not report.valid
