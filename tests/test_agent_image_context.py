"""Build-Kontext des Agent-Images: Dateien für die pip-Installation."""
# ruff: noqa: F811

import tomllib
from pathlib import Path

from tests.test_agent_container import (  # noqa: F401
    ROOT,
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
    assert sandbox.logged("files") == [
        "./docker/agent/Dockerfile",
        "./project/LICENSE",
        "./project/README.md",
        "./project/pyproject.toml",
        "./project/src/ki_dev/__init__.py",
        "./project/src/ki_dev/agent_dev_volumes.py",
        "./project/src/ki_dev/agent_repo_contract.py",
        "./project/src/ki_dev/agent_workspace.py",
        "./project/src/ki_dev/build_lock.py",
        "./project/src/ki_dev/config_sources.py",
        "./project/src/ki_dev/runtime_version.py",
        "./project/src/ki_dev/tool-versions.json",
        "./project/src/ki_dev/tool_versions.py",
        "./project/src/ki_dev/xdg_paths.py",
    ]
    assert not Path(sandbox.logged("context")[0]).exists()


def test_build_stops_without_readme_before_docker(sandbox):
    """Kein Ersatzpfad: Ohne README.md bricht hatchling im Image ab."""
    fake_python(sandbox, sandbox.repo / ".venv/bin/python", "FROM=venv")
    (sandbox.repo / "README.md").unlink()
    _, _, stderr = sandbox.run("build", retcode=1)
    assert "README.md" in stderr
    assert not (sandbox.log / "args").exists()


def test_build_context_holds_project_metadata_files(sandbox):
    """Jede Paketdatei aus pyproject.toml liegt im Kontext."""
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text())
    project = pyproject["project"]
    names = [project["readme"], *project["license-files"]]
    fake_python(sandbox, sandbox.repo / ".venv/bin/python", "FROM=venv")
    sandbox.run("build")
    expected = {f"./project/{name}" for name in names}
    assert expected <= set(sandbox.logged("files"))
