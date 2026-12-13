"""Fassung von ki_dev im Container: Prüfsumme und Abgleich vor dem
ersten Agentenaufruf (rfvy)."""

import json
import sys
from dataclasses import replace

import pytest
from plumbum import local

from ki_dev.adapter.executors import ContainerProcess
from ki_dev.adapter.executors import container as container_module
from ki_dev.adapter.executors.contract import TurnStatus
from ki_dev.package_digest import PACKAGE_DIR, package_digest
from tests.container_probe import (
    CONTAINER_PACKAGE,
    is_package_probe,
    package_report,
)
from tests.test_container_process import LAUNCHER, _result
from tests.test_setup_runtime import ROOT

OTHER = "0" * 64


def test_module_prints_package_path_and_digest():
    with local.env(PYTHONPATH=str(ROOT / "src")):
        _, stdout, _ = local[sys.executable].run(
            args=["-m", "ki_dev.package_digest"], retcode=0, timeout=60
        )
    assert json.loads(stdout) == {
        "path": str(PACKAGE_DIR),
        "sha256": package_digest(PACKAGE_DIR),
    }


def test_digest_follows_content_and_names_but_not_pycache(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "a.py").write_text("a = 1\n")
    (tmp_path / "sub/b.toml").write_text("b = 2\n")
    base = package_digest(tmp_path)
    (tmp_path / "__pycache__").mkdir()
    (tmp_path / "__pycache__/a.cpython-312.pyc").write_bytes(b"\0")
    (tmp_path / "sub/__pycache__").mkdir()
    (tmp_path / "sub/__pycache__/x.pyc").write_bytes(b"\1")
    assert package_digest(tmp_path) == base
    (tmp_path / "a.py").write_text("a = 2\n")
    changed = package_digest(tmp_path)
    assert changed != base
    (tmp_path / "a.py").write_text("a = 1\n")
    (tmp_path / "a.py").rename(tmp_path / "c.py")
    assert package_digest(tmp_path) not in (base, changed)


@pytest.fixture
def launcher(monkeypatch):
    """Nachgestellter Launcher; ``probe`` antwortet der Paketprüfung."""
    state = {"probe": _result(stdout=package_report())}
    calls = []

    def run(argv, **kwargs):
        if argv[1] == "stop":
            return _result()
        command = argv[argv.index("run") + 1:]
        calls.append((command, kwargs["timeout_s"]))
        if is_package_probe(argv):
            return state["probe"]
        return _result()

    monkeypatch.setattr(container_module, "run_cli_turn", run)
    state["calls"] = calls
    return state


def _agent_calls(calls):
    return [command for command, _ in calls
            if command[0] not in ("test", "python")]


def _start(cwd, process=None):
    process = process or ContainerProcess(LAUNCHER, "agent:test")
    return process(["claude", "-p"], stdin="", cwd=cwd)


def test_other_digest_outside_workdir_stops_before_agent(
    launcher, tmp_path
):
    launcher["probe"] = _result(stdout=package_report(sha256=OTHER))
    result = _start(tmp_path)
    assert result.status is TurnStatus.START_ERROR
    assert "weicht von der Fassung des Laufs ab" in result.error
    assert CONTAINER_PACKAGE in result.error
    assert _agent_calls(launcher["calls"]) == []


@pytest.mark.parametrize("probe", [
    replace(_result(TurnStatus.NONZERO_EXIT), stderr=(
        "No module named ki_dev.package_digest"
    )),
    _result(stdout="kein JSON"),
    _result(stdout=json.dumps({"path": CONTAINER_PACKAGE})),
    _result(stdout=json.dumps({"path": CONTAINER_PACKAGE,
                               "sha256": "kurz"})),
])
def test_missing_module_or_invalid_output_counts_as_mismatch(
    launcher, tmp_path, probe
):
    launcher["probe"] = probe
    result = _start(tmp_path)
    assert result.status is TurnStatus.START_ERROR
    assert "weicht von der Fassung des Laufs ab" in result.error
    assert "ki_dev.package_digest" in result.error
    assert f"Exitcode {probe.exit_code}" in result.error
    assert "No module named" not in result.error
    assert _agent_calls(launcher["calls"]) == []


def test_workdir_with_own_package_is_accepted_without_probe(
    launcher, tmp_path
):
    (tmp_path / "src/ki_dev").mkdir(parents=True)
    launcher["probe"] = _result(TurnStatus.NONZERO_EXIT)
    assert _start(tmp_path).status is TurnStatus.OK
    assert [c for c, _ in launcher["calls"]] == [
        launcher["calls"][0][0], ["claude", "-p"],
    ]
    assert launcher["calls"][0][0][0] == "test"


@pytest.mark.parametrize(
    "relative", ["src/ki_dev", "src/ki_dev_alt/x", "other/ki_dev"]
)
def test_reported_workdir_path_without_own_package_is_rejected(
    launcher, tmp_path, relative
):
    (tmp_path / "src/ki_dev_alt").mkdir(parents=True)
    path = f"{tmp_path.resolve()}/{relative}"
    launcher["probe"] = _result(stdout=package_report(path, OTHER))
    result = _start(tmp_path)
    assert result.status is TurnStatus.START_ERROR
    assert path in result.error
    assert _agent_calls(launcher["calls"]) == []


def test_launcher_gets_package_of_the_process_not_the_container(
    monkeypatch, tmp_path
):
    seen = []

    def run(argv, **kwargs):
        seen.append((argv, kwargs["env"]))
        return _result(stdout=package_report())

    monkeypatch.setattr(container_module, "run_cli_turn", run)
    ContainerProcess(LAUNCHER, "agent:test")(
        ["true"], stdin="", cwd=tmp_path
    )
    assert len(seen) == 3
    for argv, env in seen:
        assert env["KI_DEV_AGENT_PACKAGE"] == str(PACKAGE_DIR)
        assert "KI_DEV_AGENT_PACKAGE" not in argv


@pytest.mark.parametrize("sha256", [None, OTHER])
def test_check_runs_once_per_workdir_and_process(
    launcher, tmp_path, sha256
):
    launcher["probe"] = _result(stdout=package_report(sha256=sha256))
    other = tmp_path / "other"
    other.mkdir()
    process = ContainerProcess(LAUNCHER, "agent:test")
    for cwd in (tmp_path, tmp_path / ".", other):
        _start(cwd, process)
    probes = [c for c, _ in launcher["calls"] if c[0] == "python"]
    assert len(probes) == 2
    _start(tmp_path)
    probes = [c for c, _ in launcher["calls"] if c[0] == "python"]
    assert len(probes) == 3


@pytest.mark.parametrize(
    "status", [TurnStatus.TIMEOUT, TurnStatus.START_ERROR]
)
def test_probe_timeout_and_start_error_keep_status_and_retry(
    launcher, tmp_path, status
):
    launcher["probe"] = _result(status, error="Docker weg")
    process = ContainerProcess(LAUNCHER, "agent:test")
    result = _start(tmp_path, process)
    assert result.status is status
    assert "weicht" not in result.error
    launcher["probe"] = _result(stdout=package_report())
    assert _start(tmp_path, process).status is TurnStatus.OK


@pytest.mark.parametrize("timeout_s", [1, 5])
def test_check_shares_the_deadline_of_the_call(
    launcher, tmp_path, monkeypatch, timeout_s
):
    clock = iter([100.0, 101.0, 103.0])
    monkeypatch.setattr(container_module.time, "monotonic",
                        lambda: next(clock))
    result = ContainerProcess(LAUNCHER, "agent:test")(
        ["claude"], stdin="", cwd=tmp_path, timeout_s=timeout_s
    )
    timeouts = [timeout for _, timeout in launcher["calls"]]
    if timeout_s == 1:
        assert result.status is TurnStatus.TIMEOUT
        assert timeouts == [1]
    else:
        assert result.status is TurnStatus.OK
        assert timeouts == [5, 4, 2]
