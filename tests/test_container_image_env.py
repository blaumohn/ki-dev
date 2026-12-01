"""Das Image eines Container-Prozesses kommt nur aus seinem Feld."""

import json
import os
from pathlib import Path

import pytest

from ki_dev.adapter.executors import ContainerProcess
from ki_dev.adapter.executors import container as container_module
from ki_dev.adapter.executors.contract import TurnStatus
from ki_dev.runner.container import agent_image, container_process
from tests.test_container_process import _result
from tests.test_runner_profile import BASE
from tests.test_runner_profile import profile as load_test_profile

pytestmark = pytest.mark.usefixtures("image_present")


def _launches(monkeypatch, failure):
    """Launcher-Aufrufe aufzeichnen; der Agentenaufruf scheitert."""
    calls = []

    def run(argv, **kwargs):
        calls.append((argv, kwargs))
        if "test" in argv or argv[1] == "stop":
            return _result()
        if failure == "interrupt":
            raise KeyboardInterrupt
        return _result(TurnStatus.TIMEOUT, error="Zeit")

    monkeypatch.setattr(container_module, "run_cli_turn", run)
    return calls


def _call(process, cwd, env, failure):
    if failure == "interrupt":
        with pytest.raises(KeyboardInterrupt):
            process(["codex"], stdin="", cwd=cwd, env=env)
    else:
        result = process(["codex"], stdin="", cwd=cwd, env=env)
        assert result.status is TurnStatus.TIMEOUT


def _assert_image(calls, image):
    """Sichtbarkeitsprüfung, Agentenaufruf und stop: Tag nur in der
    Launcher-Umgebung, nie in argv."""
    assert len(calls) == 3
    assert "test" in calls[0][0]
    assert calls[1][0][-2:] == ["run", "codex"]
    assert calls[2][0][1] == "stop"
    for argv, kwargs in calls:
        assert kwargs["env"]["KI_DEV_AGENT_IMAGE"] == image
        assert "KI_DEV_AGENT_IMAGE" not in argv
        assert image not in argv


@pytest.mark.parametrize("failure", ["timeout", "interrupt"])
def test_profile_image_reaches_every_launcher_call(
    tmp_path, monkeypatch, failure,
):
    monkeypatch.setenv("KI_DEV_AGENT_IMAGE", "host:other")
    launcher = tmp_path / "agent-container"
    launcher.touch()
    loaded = load_test_profile(tmp_path, BASE + (
        "[container]\nlauncher = " + json.dumps(str(launcher))
        + '\nimage = "profil:1"\n'
    ))
    process = container_process(
        loaded.container, agent_image(loaded.container, os.environ)
    )
    calls = _launches(monkeypatch, failure)
    _call(process, tmp_path, {}, failure)
    _assert_image(calls, "profil:1")


@pytest.mark.parametrize("failure", ["timeout", "interrupt"])
def test_host_and_call_variable_do_not_change_the_image(
    tmp_path, monkeypatch, failure,
):
    monkeypatch.setenv("KI_DEV_AGENT_IMAGE", "host:other")
    call_env = {"TURN_VALUE": "value", "KI_DEV_AGENT_IMAGE": "call:1"}
    original_env = dict(call_env)
    calls = _launches(monkeypatch, failure)
    process = ContainerProcess(
        Path("/runtime/scripts/agent-container"), "fest:1"
    )
    _call(process, tmp_path, call_env, failure)
    _assert_image(calls, "fest:1")
    for argv, _ in calls[:-1]:
        assert argv[argv.index("--env") + 1] == "TURN_VALUE"
    assert call_env == original_env
