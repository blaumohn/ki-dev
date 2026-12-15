"""Launcher: /workspace/NAME aus den gewählten Mount-Dateien."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from tests.test_agent_container import (
    ROOT,
    _worktree,
    compose_files,
    overlay_files,
)
from tests.test_agent_container import sandbox as sandbox  # noqa: F401


def write_document(sandbox, name, *targets, source=None):
    volumes = [
        {"type": "bind", "source": source or f"/src/{name}",
         "target": target}
        for target in targets
    ]
    document = {"services": {"agent": {"volumes": volumes}}}
    (sandbox.log / f"{name}.json").write_text(json.dumps(document))


def started_overlay(sandbox):
    [overlay] = overlay_files(sandbox, sandbox.logged("args"))
    return json.loads(Path(overlay).read_text())["services"]["agent"]


def test_start_in_first_chosen_repo(sandbox):
    sandbox.run("-m", "mdman,devkit", "run", "true")
    agent = started_overlay(sandbox)
    assert agent["working_dir"] == "/workspace/mdman"
    assert agent["tmpfs"] == [
        "/workspace/mdman/.claude:rw,nosuid,nodev,mode=1777",
        "/workspace/devkit/.claude:rw,nosuid,nodev,mode=1777",
    ]
    assert agent["volumes"] == []


def test_launcher_checkout_as_repo_has_read_only_access(sandbox):
    write_document(
        sandbox, "devkit", "/workspace/ki-dev", source=str(sandbox.repo)
    )
    sandbox.run("-m", "devkit", "run", "true")
    [access] = started_overlay(sandbox)["volumes"]
    assert access["source"] == str(
        sandbox.repo.resolve() / "docker/agent-settings/access"
    )
    assert access["target"] == (
        "/workspace/ki-dev/docker/agent-settings/access"
    )
    assert access["read_only"] is True


@pytest.mark.parametrize(
    ("documents", "message"),
    [
        (
            {"mdman": ["/workspace"]},
            "mdman.yaml: services.agent.volumes.0.target: "
            "/workspace selbst",
        ),
        (
            {"mdman": ["/workspace/devkit"]},
            "mdman.yaml: /workspace/devkit belegt schon devkit.yaml",
        ),
        (
            {"mdman": ["/workspace/a", "/workspace/b"]},
            "mdman.yaml: services.agent.volumes.1.target: "
            "zweites Repo-Ziel",
        ),
    ],
)
def test_invalid_workspace_stops_before_compose_run(
    sandbox, documents, message
):
    for name, targets in documents.items():
        write_document(sandbox, name, *targets)
    _, _, stderr = sandbox.run(
        "-m", "devkit,mdman", "run", "true", retcode=2
    )
    assert f"agent-container: {message}" in stderr
    assert not (sandbox.log / "args").exists()


def test_worktree_mode_applies_mounts_and_keeps_host_path(
    sandbox, tmp_path
):
    _, bau = _worktree(tmp_path)
    sandbox.run("--workdir", str(bau), "-m", "devkit", "run", "true")
    args = sandbox.logged("args")
    assert args[args.index("-w") + 1] == str(bau)
    assert str(sandbox.repo / "compose.workdir.yaml") in compose_files(
        args
    )
    agent = started_overlay(sandbox)
    assert agent["working_dir"] == "/workspace/devkit"


def test_compose_and_image_name_no_checkout_under_workspace():
    compose = yaml.safe_load((ROOT / "compose.yaml").read_text())
    agent = compose["services"]["agent"]
    targets = [volume["target"] for volume in agent["volumes"]]
    assert not [t for t in targets if t.startswith("/workspace")]
    assert not [t for t in agent["tmpfs"] if "/workspace" in t]
    assert "working_dir" not in agent
    flow_path = agent["environment"]["KI_DEV_FLOW_PATH"]
    assert flow_path == "${KI_DEV_AGENT_FLOW_PATH:-}"
    dockerfile = (ROOT / "docker/agent/Dockerfile").read_text()
    assert "PYTHONPATH" not in dockerfile


def test_template_and_help_name_workspace_repos(sandbox):
    template = (ROOT / "docker/agent/mount.example.yaml").read_text()
    assert "target: /workspace/NAME" in template
    assert "repo: /workspace/NAME" in template
    assert "first chosen" in template
    _, stdout, _ = sandbox.run("--help")
    assert "/workspace/NAME" in stdout
    assert "startet im Repo der ersten Mount-Datei" in stdout
