"""Image-venv des Agent-Containers unter /opt/venv.

Der Entrypoint prüft vor dem Start, ob das venv zum Image passt.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from plumbum import local

ROOT = Path(__file__).resolve().parents[1]
ENTRYPOINT = ROOT / "docker/agent/entrypoint.sh"
VENV = "/opt/venv"


def volume_targets(compose_file):
    document = yaml.safe_load((ROOT / compose_file).read_text())
    return [
        volume["target"]
        for volume in document["services"]["agent"]["volumes"]
        if volume["type"] == "volume"
    ]


def image_env():
    """ENV-Werte des Dockerfiles, Fortsetzungszeilen zusammengefügt."""
    dockerfile = (ROOT / "docker/agent/Dockerfile").read_text()
    text = dockerfile.replace("\\\n", " ")
    env = {}
    for line in text.splitlines():
        if line.startswith("ENV "):
            for pair in line.split()[1:]:
                key, _, value = pair.partition("=")
                env[key] = value
    return env


def test_image_venv_lies_in_opt_venv():
    dockerfile = (ROOT / "docker/agent/Dockerfile").read_text()
    assert f"python -m venv {VENV} " in dockerfile
    install = f"{VENV}/bin/pip install -r /opt/requirements.txt"
    assert install in dockerfile
    assert "COPY requirements.txt /opt/requirements.txt" in dockerfile
    assert "/opt/project" not in dockerfile
    env = image_env()
    assert env["VIRTUAL_ENV"] == VENV
    assert f"{VENV}/bin" in env["PATH"].split(":")
    assert "/workspace/.venv" not in dockerfile


@pytest.mark.parametrize(
    "compose_file", ["compose.yaml", "compose.fresh.yaml"]
)
def test_venv_volume_targets_opt_venv(compose_file):
    targets = volume_targets(compose_file)
    assert VENV in targets
    assert "/workspace/.venv" not in targets


def run_entrypoint(tmp_path, pip_first_line):
    """Startet den Entrypoint ohne Docker, venv unter tmp_path."""
    venv = tmp_path / "venv"
    (venv / "bin").mkdir(parents=True)
    if pip_first_line is not None:
        (venv / "bin/pip").write_text(
            pip_first_line.format(venv=venv) + "\nimport pip\n"
        )
    empty_path = tmp_path / "leer"
    empty_path.mkdir()
    # Vorhandene Anmeldedatei: der Entrypoint kopiert
    # /run/claude-host.json nicht.
    (tmp_path / ".claude.json").write_text("{}")
    return local["/usr/bin/env"].run(
        args=[
            "-i",
            f"HOME={tmp_path}",
            f"VIRTUAL_ENV={venv}",
            f"PATH={empty_path}",
            "/bin/sh",
            str(ENTRYPOINT),
            "/bin/sh",
            "-c",
            "echo gestartet",
        ],
        retcode=None,
        timeout=10,
    )


def test_entrypoint_starts_command_when_pip_matches(tmp_path):
    code, out, err = run_entrypoint(tmp_path, "#!{venv}/bin/python3")
    assert (code, out, err) == (0, "gestartet\n", "")


@pytest.mark.parametrize(
    "first_line",
    [
        "#!/workspace/.venv/bin/python",
        # Gleicher Interpretername, anderes venv: nur das Präfix zählt.
        "#!{venv}-alt/bin/python3",
        "",
    ],
)
def test_entrypoint_rejects_foreign_venv(tmp_path, first_line):
    code, out, err = run_entrypoint(tmp_path, first_line)
    assert code == 1
    assert out == ""
    assert "altes venv-Volume" in err
    assert "scripts/agent-container reset" in err


def test_entrypoint_rejects_missing_pip(tmp_path):
    code, out, err = run_entrypoint(tmp_path, None)
    assert code == 1
    assert out == ""
    assert "fehlt bin/pip" in err
    assert "scripts/agent-container reset" in err


def test_shim_runs_cli_main_of_bound_package_without_isolation():
    """ki-dev im Container lädt ki_dev über PYTHONPATH (/opt/ki-dev)."""
    shim = (ROOT / "docker/agent/ki-dev").read_text()
    assert shim.startswith("#!/bin/sh\n")
    assert (
        "exec /opt/venv/bin/python -c "
        "'from ki_dev.cli import main; main()' \"$@\""
    ) in shim
    [command] = [line for line in shim.splitlines()
                 if line.startswith("exec ")]
    assert " -I" not in command
    assert "PYTHONPATH=" not in shim
    dockerfile = (ROOT / "docker/agent/Dockerfile").read_text()
    copy = "COPY docker/agent/ki-dev /opt/agent-bin/ki-dev"
    assert copy in dockerfile
    assert "ki-dev.deps=${AGENT_DEPS}" in dockerfile
    env = image_env()
    path = env["PATH"].split(":")
    assert path.index("/opt/agent-bin") < path.index(f"{VENV}/bin")
