"""Image-Auswahl bleibt in der Host-Umgebung aller Launcher-Aufrufe."""

from pathlib import Path

import pytest

from ki_dev.adapter.executors import ContainerProcess
from ki_dev.adapter.executors import container as container_module
from ki_dev.adapter.executors.contract import TurnStatus
from ki_dev.tool_versions import image_tag
from tests.test_container_process import _result


@pytest.mark.parametrize("override", [None, "host", "call"])
@pytest.mark.parametrize("failure", ["timeout", "interrupt"])
def test_run_and_stop_share_host_image(
    tmp_path, monkeypatch, override, failure,
):
    monkeypatch.delenv("KI_DEV_AGENT_IMAGE", raising=False)
    expected = image_tag()
    call_env = {"TURN_VALUE": "value"}
    if override is not None:
        expected = "custom-agent:fixed"
        if override == "host":
            monkeypatch.setenv("KI_DEV_AGENT_IMAGE", expected)
        else:
            call_env["KI_DEV_AGENT_IMAGE"] = expected

        def forbidden():
            pytest.fail("Expliziter Tag benötigt keine Versionsquelle")

        monkeypatch.setattr(container_module, "image_tag", forbidden)
    original_env = dict(call_env)
    calls = []

    def run(argv, **kwargs):
        calls.append((argv, kwargs))
        if "test" in argv or argv[1] == "stop":
            return _result()
        if failure == "interrupt":
            raise KeyboardInterrupt
        return _result(TurnStatus.TIMEOUT, error="Zeit")

    monkeypatch.setattr(container_module, "run_cli_turn", run)
    process = ContainerProcess(Path("/runtime/scripts/agent-container"))
    if failure == "interrupt":
        with pytest.raises(KeyboardInterrupt):
            process(["codex"], stdin="", cwd=tmp_path, env=call_env)
    else:
        result = process(
            ["codex"], stdin="", cwd=tmp_path, env=call_env
        )
        assert result.status is TurnStatus.TIMEOUT
    assert len(calls) == 3
    assert calls[-1][0][1] == "stop"
    for argv, kwargs in calls:
        assert kwargs["env"]["KI_DEV_AGENT_IMAGE"] == expected
        assert "KI_DEV_AGENT_IMAGE" not in argv
    for argv, _ in calls[:-1]:
        assert argv[argv.index("--env") + 1] == "TURN_VALUE"
    assert call_env == original_env
