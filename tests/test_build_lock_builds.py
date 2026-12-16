"""Bausperre in den echten Bauskripten: setup-runtime.sh und
agent-container build. pip und docker sind Attrappen, die an einer
Signaldatei warten; die Sperre ist echtes fcntl.flock.
"""
# ruff: noqa: F811

from __future__ import annotations

import os
import signal
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from plumbum import local

from ki_dev.build_lock import build_running
from tests.test_agent_container import sandbox  # noqa: F401
from tests.test_build_lock import hold_lock, status, wait_for
from tests.test_setup_runtime import project  # noqa: F401

# Wartet bei buildx build auf go-build, bei image rm auf go-rm.
DOCKER_GATE = """\
gate() {
  touch "$FAKE_LOG/at-$1"
  while [ ! -f "$FAKE_LOG/go-$1" ]; do sleep 0.05; done
}
case "$1 $2" in
  "buildx build") gate build ;;
  "image rm") gate rm ;;
esac
"""


SETUP_RUNTIME = local["bash"]["scripts/setup-runtime.sh"]


def runtime_env(user_dir: Path, data: Path, gate=None) -> dict:
    """Umgebung von setup-runtime.sh; direkt statt über make, das den
    Exitcode 3 verdeckte."""
    return {
        **os.environ,
        "HOME": str(user_dir),
        "XDG_DATA_HOME": str(data.parent),
        "KI_DEV_SETUP_PYTHON": sys.executable,
        "PIP_NO_INDEX": "1",
        "PIP_CONFIG_FILE": "/dev/null",
        "PYTHONPATH": "",
        "TEST_BUILD_GATE": str(gate or ""),
    }


@pytest.fixture
def runtime(project, tmp_path, monkeypatch):
    data_home = tmp_path / "data"
    monkeypatch.setenv("XDG_DATA_HOME", str(data_home))
    gate = tmp_path / "gate"
    gate.mkdir()
    return project, tmp_path / "user", data_home / "ki-dev", gate


@pytest.mark.parametrize("fails", [False, True])
def test_runtime_build_holds_lock_until_it_ends(runtime, fails):
    repo, user_dir, data, gate = runtime
    process = SETUP_RUNTIME.popen(
        cwd=repo, env=runtime_env(user_dir, data, gate)
    )
    try:
        wait_for(gate / "started")
        info = build_running(data, wait=False)
        assert info.startswith(f"Runtime-Bau aus {repo}, Commit ")
        if fails:
            (gate / "fail").touch()
        (gate / "go").touch()
    finally:
        process.communicate(timeout=120)
    assert (process.returncode != 0) is fails
    assert build_running(data, wait=False) is None


def test_second_runtime_build_stops_while_locked(runtime):
    repo, user_dir, data, gate = runtime
    with hold_lock(data, "image", "/anderes/repo"):
        code, _, stderr = SETUP_RUNTIME.run(
            cwd=repo, env=runtime_env(user_dir, data, gate),
            retcode=None, timeout=120,
        )
    assert code == 3
    assert stderr.startswith("Bau läuft: Image-Bau aus /anderes/repo, ")
    assert not (data / "versions").exists()
    assert not (gate / "started").exists()


def test_killed_runtime_build_frees_lock(runtime, capsys):
    repo, user_dir, data, gate = runtime
    process = SETUP_RUNTIME.popen(
        cwd=repo, env=runtime_env(user_dir, data, gate),
        start_new_session=True,
    )
    try:
        wait_for(gate / "started")
        assert build_running(data, wait=False) is not None
    finally:
        os.killpg(process.pid, signal.SIGKILL)
        process.communicate(timeout=30)
    assert status() == 0
    assert capsys.readouterr().out == "kein Bau\n"
    code, _, stderr = SETUP_RUNTIME.run(
        cwd=repo, env=runtime_env(user_dir, data),
        retcode=None, timeout=120,
    )
    assert code == 0, stderr


def image_data(sandbox) -> Path:
    """DATA des Image-Baus: HOME=sandbox.auth, ohne XDG_DATA_HOME."""
    return sandbox.auth / ".local/share/ki-dev"


def test_image_build_holds_lock_until_old_tags_are_removed(sandbox):
    docker = sandbox.bin / "docker"
    head, body = docker.read_text().split("\n", 1)
    docker.write_text(f"{head}\n{DOCKER_GATE}{body}")
    (sandbox.log / "image-ls").write_text("ki-dev-agent:alt\n")
    data = image_data(sandbox)
    with ThreadPoolExecutor(max_workers=1) as pool:
        build = pool.submit(sandbox.run, "build")
        for step in ("build", "rm"):
            wait_for(sandbox.log / f"at-{step}", timeout=10)
            info = build_running(data, wait=False)
            expected = f"Image-Bau aus {sandbox.repo}, PID "
            assert info.startswith(expected)
            (sandbox.log / f"go-{step}").touch()
        build.result(timeout=15)
    assert "image rm ki-dev-agent:alt" in sandbox.logged("image-calls")
    assert build_running(data, wait=False) is None


def test_second_image_build_stops_while_locked(sandbox):
    with hold_lock(image_data(sandbox), "runtime", "/runtime/repo"):
        _, _, stderr = sandbox.run("build", retcode=3)
    expected = "Bau läuft: Runtime-Bau aus /runtime/repo, "
    assert stderr.startswith(expected)
    assert not (sandbox.log / "args").exists()
