"""Build-Kontext des Agent-Images: docker/agent und requirements.txt."""
# ruff: noqa: F811

from pathlib import Path

from ki_dev.agent_image_sources import context_entries
from tests.agent_container_fakes import deps_label
from tests.test_agent_container import (  # noqa: F401
    fake_python,
    sandbox,
)


def test_build_falls_back_to_system_python(sandbox):
    (sandbox.repo / ".venv/bin/python").unlink()
    fake_python(sandbox, sandbox.bin / "python3", "FROM=system")
    sandbox.run("build")
    args = sandbox.logged("args")
    assert args[:5] == [
        "buildx",
        "build",
        "--load",
        "--build-arg",
        "FROM=system",
    ]
    assert args[-3:-1] == [
        "-f",
        sandbox.logged("context")[0] + "/docker/agent/Dockerfile",
    ]
    assert not Path(sandbox.logged("context")[0]).exists()


def test_build_context_holds_only_agent_files_and_requirements(sandbox):
    """Kein project/ und keine Datei aus src/ (Weg B)."""
    fake_python(sandbox, sandbox.repo / ".venv/bin/python", "FROM=venv")
    (sandbox.repo / "docker/agent/ki-dev").write_text("#!/bin/sh\n")
    sandbox.run("build")
    files = sandbox.logged("files")
    assert files == [
        "./docker/agent/Dockerfile",
        "./docker/agent/ki-dev",
        "./requirements.txt",
    ]
    entries = context_entries(sandbox.repo)
    assert files == [f"./{name}" for name, _ in entries]


def test_build_passes_dependency_digest_as_build_arg(sandbox):
    fake_python(sandbox, sandbox.repo / ".venv/bin/python", "FROM=venv")
    sandbox.run("build")
    args = sandbox.logged("args")
    digest = deps_label(sandbox.repo / "pyproject.toml")
    assert args[args.index(f"AGENT_DEPS={digest}") - 1] == "--build-arg"


def test_build_stops_without_pyproject_before_docker(sandbox):
    """Ohne pyproject.toml weder Hash noch Kontext: kein Ersatzwert."""
    fake_python(sandbox, sandbox.repo / ".venv/bin/python", "FROM=venv")
    (sandbox.repo / "pyproject.toml").unlink()
    _, _, stderr = sandbox.run("build", retcode=1)
    assert f"{sandbox.repo.resolve()}" in stderr
    assert "pyproject.toml" in stderr
    assert "Traceback" not in stderr
    assert not (sandbox.log / "args").exists()
    assert not (sandbox.log / "image-calls").exists()
