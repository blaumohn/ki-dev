"""Offline-Vertrag: Container-Profil und Docker-Skip ohne Agenten."""

import subprocess
from types import SimpleNamespace

import pytest

from ki_dev.runner.profile import load_profile
from tests.live import support, test_live_container

executor = test_live_container.executor
container_profile = test_live_container.container_profile
live_profile = support.live_profile
live_paths = support.live_paths


def test_container_profile_uses_shared_models(container_profile):
    profile = load_profile(container_profile)
    assert profile.container == {}
    assert profile.limits["run"]["max_agent_calls"] == 3
    for role in ("worker", "review"):
        assert profile.roles[role]["executor"] == "codex"
        assert profile.roles[role]["model"] == support.MODELS["codex"]
    check, = profile.tests
    assert check["argv"][:2] == ["python", "-c"]
    assert "KI_DEV_AGENT_CONTAINER" in check["argv"][2]


def test_missing_docker_skips_before_process(monkeypatch):
    monkeypatch.setattr("shutil.which", lambda *_a, **_kw: None)

    def forbidden(*args, **kwargs):
        pytest.fail("Ohne Docker darf kein Prozess starten")

    monkeypatch.setattr(subprocess, "run", forbidden)
    with pytest.raises(pytest.skip.Exception, match="Docker fehlt"):
        test_live_container.require_docker({"PATH": "/missing"})


@pytest.mark.parametrize("failure", ["exit", "timeout", "oserror"])
def test_unavailable_docker_skips_with_reason(monkeypatch, failure):
    monkeypatch.setattr("shutil.which", lambda *_a, **_kw: "/docker")

    def unavailable(*args, **kwargs):
        if failure == "timeout":
            raise subprocess.TimeoutExpired("docker info", 30)
        if failure == "oserror":
            raise OSError("Docker fehlt")
        return SimpleNamespace(returncode=1, stderr="Daemon fehlt")

    monkeypatch.setattr(subprocess, "run", unavailable)
    with pytest.raises(pytest.skip.Exception, match="nicht erreichbar"):
        test_live_container.require_docker({"PATH": "/docker"})
