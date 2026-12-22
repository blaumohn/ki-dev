"""Basisprüfung des Starts: ``[[tests]]`` vor dem ersten Agentenaufruf,
über die CLI mit echten Prüfbefehlen."""

import json
import sys
import threading

import pytest

from ki_dev.adapter.executors import TurnStatus
from ki_dev.adapter.mock import MockAnswers
from ki_dev.ops.checks import preflight
from ki_dev.ops.checks.preflight_config import CommandResult
from ki_dev.run_store import RunStore
from ki_dev.runner import cli
from tests import test_runner_cli_package as base
from tests.container_probe import patch_container_run
from tests.start_input_helpers import (
    add_container,
    assert_finished,
    assert_halted,
    investigate_profile,
    invoke_flow,
    set_refs,
    start_flow,
)
from tests.test_container_process import _result
from tests.test_start_inputs import work as work

pytestmark = pytest.mark.real_setup

project = base.project
HEADLINE = "Prüfbefehle auf der unveränderten Basis rot"
RED = "raise SystemExit(1)"
GREEN = "pass"


@pytest.fixture(autouse=True)
def without_setup(monkeypatch):
    """Ohne Beads-Speicher; Eingabe- und Basisprüfung laufen echt."""
    for name in ("check_setup", "check_lengths"):
        monkeypatch.setattr(cli, name, lambda *_: None)


def _check(name, code, **fields):
    argv = [sys.executable, "-c", code]
    entry = {"name": name, "argv": argv, **fields}
    lines = (f"{k} = {json.dumps(v)}\n" for k, v in entry.items())
    return "[[tests]]\n" + "".join(lines)


def _with_checks(path, *entries):
    """``[[tests]]`` des Profils durch ``entries`` ersetzen."""
    head = path.read_text().split("[[tests]]")[0]
    path.write_text(head + "".join(entries))
    return path


def _profile(tmp_path, project, *entries, **options):
    return _with_checks(
        base.profile(tmp_path, project, **options), *entries
    )


def _logging(log, name, code=GREEN):
    """Prüfcode, der seinen Start in ``log`` festhält."""
    return f"open({str(log)!r}, 'a').write('{name}\\n'); {code}"


def _logged_agent(monkeypatch, log):
    """Schreibender Mock, dessen Aufrufe ebenfalls in ``log`` stehen."""
    calls = base.writing_mock(monkeypatch)
    ask = MockAnswers.ask

    def agent(self, request):
        with log.open("a") as stream:
            stream.write("agent\n")
        return ask(self, request)

    monkeypatch.setattr(MockAnswers, "ask", agent)
    return calls


def _reports(project):
    """Prüfartefakte im Arbeitsordner in ihrer Reihenfolge."""
    directory = project / ".local" / "handoff" / "preflight"
    return [
        json.loads(path.read_text())
        for path in sorted(directory.glob("*.json"))
    ]


def test_red_base_halts_before_agent_and_without_run(
    tmp_path, project, monkeypatch,
):
    path = _profile(tmp_path, project, _check("unit", RED))
    err = assert_halted(tmp_path, monkeypatch, "implement", path)
    assert HEADLINE in err
    assert "- unit: FAIL exit=1" in err
    assert "Vollständig: .local/handoff/preflight/" in err
    assert "base_check = false" in err


def test_all_red_checks_are_named(tmp_path, project, monkeypatch):
    path = _profile(
        tmp_path, project, _check("eins", RED), _check("zwei", GREEN),
        _check("drei", RED, stage="final"),
    )
    err = assert_halted(tmp_path, monkeypatch, "implement", path)
    assert "- eins: FAIL" in err
    assert "- drei: FAIL" in err
    assert "- zwei:" not in err


def test_red_final_check_halts(tmp_path, project, monkeypatch):
    path = _profile(
        tmp_path, project, _check("unit", GREEN),
        _check("suite", RED, stage="final"),
    )
    err = assert_halted(tmp_path, monkeypatch, "implement", path)
    assert "- suite: FAIL" in err


def test_opted_out_check_starts_but_fails_the_preflight(
    tmp_path, project, monkeypatch,
):
    calls = base.writing_mock(monkeypatch)
    path = _profile(
        tmp_path, project, _check("auftrag", RED, base_check=False)
    )
    result = start_flow(tmp_path, "implement", path)
    assert calls, (result.output, result.exception)
    assert HEADLINE not in result.output
    assert json.loads(result.stdout)["status"] != "finished"
    first = _reports(project)[0]
    assert first["valid"] is False
    assert [
        (item["name"], item["status"]) for item in first["commands"]
    ] == [("auftrag", "fail")]
    record = RunStore(tmp_path / "runs", "r").load_record()
    saved = record["data"]["profile"]
    assert saved["tests"][0]["base_check"] is False


def test_green_base_starts_as_before(tmp_path, project, monkeypatch):
    log = tmp_path / "log"
    _logged_agent(monkeypatch, log)
    path = _profile(
        tmp_path, project,
        _check("unit", _logging(log, "unit")),
        _check("suite", _logging(log, "suite"), stage="final"),
        _check("auftrag", _logging(log, "auftrag"), base_check=False),
    )
    assert_finished(start_flow(tmp_path, "implement", path))
    seen = log.read_text().split()
    assert seen[:seen.index("agent")] == ["unit", "suite"]
    assert "auftrag" in seen


def test_without_profile_checks_nothing_runs_on_base(
    tmp_path, project, monkeypatch,
):
    log = tmp_path / "log"
    _logged_agent(monkeypatch, log)
    command = [sys.executable, "-c", _logging(log, "projekt")]
    (project / "pyproject.toml").write_text(
        "[tool.ki-dev.handoff.preflight]\n"
        f'checks = [{{name = "projekt", argv = {json.dumps(command)}, '
        "timeout_s = 30}]\n"
    )
    path = _profile(tmp_path, project)
    assert_finished(start_flow(tmp_path, "implement", path))
    assert log.read_text().split()[:2] == ["agent", "projekt"]


def test_flow_without_preflight_runs_nothing_on_base(
    tmp_path, work, monkeypatch,
):
    log = tmp_path / "log"
    calls = _logged_agent(monkeypatch, log)
    (work / "docs").mkdir()
    (work / "docs" / "a.md").touch()
    set_refs(monkeypatch, "docs/a.md")
    path = investigate_profile(tmp_path, work)
    with path.open("a") as stream:
        stream.write(_check("unit", _logging(log, "unit", RED)))
    result = start_flow(tmp_path, "investigate", path)
    assert calls, (result.output, result.exception)
    assert HEADLINE not in result.output
    assert "unit" not in log.read_text().split()


def test_container_runs_base_checks_after_prepare(
    tmp_path, project, monkeypatch, image_present,
):
    seen = []

    def run(argv, **_):
        if argv[1] == "stop":
            return _result()
        command = argv[argv.index("run") + 1:]
        if command[0] == "test":
            return _result()
        seen.append(command)
        if command[0] == "npm":
            return _result()
        return _result(TurnStatus.NONZERO_EXIT, stdout="im Container")

    patch_container_run(monkeypatch, run)
    (project / ".beads").mkdir()  # der Container bindet ihn ein
    path = _profile(tmp_path, project, _check("unit", GREEN))
    add_container(tmp_path, path)
    with path.open("a") as stream:
        stream.write('[[prepare]]\nargv = ["npm", "ci"]\n')
    err = assert_halted(tmp_path, monkeypatch, "implement", path)
    assert "im Container" in err
    assert seen == [["npm", "ci"], [sys.executable, "-c", GREEN]]


def test_resume_does_not_repeat_the_base_check(
    tmp_path, project, monkeypatch,
):
    log = tmp_path / "log"
    _logged_agent(monkeypatch, log)
    entry = _check("unit", _logging(log, "unit"))
    path = _profile(tmp_path, project, entry, bound=1)
    result = start_flow(tmp_path, "implement", path)
    status = json.loads(result.stdout)["status"]
    assert status == "stopped", result.output
    before = log.read_text().split()
    assert before == ["unit", "agent", "unit"]
    path.write_text(path.read_text().replace(
        "max_agent_calls = 1", "max_agent_calls = 6"
    ))
    result = invoke_flow(
        tmp_path, "implement", "resume", "r", "--profile", str(path)
    )
    assert_finished(result)
    assert log.read_text().split()[len(before):] == ["agent"]


def test_timeout_on_base_halts(tmp_path, project, monkeypatch):
    path = _profile(
        tmp_path, project,
        _check("langsam", "import time; time.sleep(30)", timeout_s=0.5),
    )
    err = assert_halted(tmp_path, monkeypatch, "implement", path)
    assert "- langsam: FAIL Timeout nach 0.5 s" in err


def test_unwritable_artifact_halts(tmp_path, project, monkeypatch):
    (project / ".local").write_text("belegt\n")
    path = _profile(tmp_path, project, _check("unit", GREEN))
    err = assert_halted(tmp_path, monkeypatch, "implement", path)
    assert "Prüfartefakt nicht schreibbar" in err
    assert "- unit: PASS" in err


class _RedPair:
    """Roter Einzelaufruf, der aktive Aufrufe unter einem Lock zählt;
    mit ``barrier`` warten beide Prüfungen aufeinander."""

    def __init__(self, barrier=None):
        self.lock = threading.Lock()
        self.active = self.peak = 0
        self.threads = set()
        self.barrier = barrier

    def __call__(self, _root, spec):
        with self.lock:
            self.active += 1
            self.peak = max(self.peak, self.active)
            self.threads.add(threading.current_thread())
        try:
            if self.barrier is not None:
                self.barrier.wait(10)
            return CommandResult(
                spec.name, spec.argv, "fail", 1, "rot", False
            )
        finally:
            with self.lock:
                self.active -= 1


@pytest.mark.parametrize("parallel", [None, 2])
def test_base_check_uses_parallel_from_profile(
    tmp_path, project, monkeypatch, parallel,
):
    runner = _RedPair(threading.Barrier(2) if parallel else None)
    monkeypatch.setattr(preflight, "_run_command", runner)
    path = _profile(
        tmp_path, project, _check("eins", RED), _check("zwei", RED),
    )
    if parallel is not None:
        path.write_text(
            path.read_text() + f"[preflight]\nparallel = {parallel}\n"
        )
    err = assert_halted(tmp_path, monkeypatch, "implement", path)
    assert "- eins: FAIL" in err
    assert "- zwei: FAIL" in err
    if parallel is None:
        assert runner.threads == {threading.current_thread()}
    assert runner.peak == (parallel or 1)
