"""Aufbau /workspace/NAME aus den Dokumenten der Mount-Dateien."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from plumbum import local

from ki_dev.agent_repo_contract import ContractError, load_mount_file
from ki_dev.agent_workspace import workspace_overlay

LAUNCHER = Path("/opt/launcher")


def bind(source, target):
    return {"type": "bind", "source": source, "target": target}


def mount(*volumes, contract=None):
    document = {"services": {"agent": {"volumes": list(volumes)}}}
    if contract is not None:
        document["x-ki-dev"] = contract
    return document


def overlay(*documents, launcher=LAUNCHER):
    named = [
        (Path(f"{name}.yaml"), document) for name, document in documents
    ]
    return workspace_overlay(named, launcher)


def test_first_repo_is_start_and_each_repo_gets_claude_tmpfs():
    result = overlay(
        ("gaksash", mount(bind("/src/gaksash", "/workspace/gaksash"))),
        ("notes", mount(bind("/src/notes", "/references-x/notes"))),
        ("beads", mount(bind("/src/beads", "/workspace/beads"))),
    )
    assert result == {
        "working_dir": "/workspace/gaksash",
        "tmpfs": [
            "/workspace/gaksash/.claude:rw,nosuid,nodev,mode=1777",
            "/workspace/beads/.claude:rw,nosuid,nodev,mode=1777",
        ],
        "volumes": [],
    }


def test_launcher_checkout_as_repo_gets_read_only_access(tmp_path):
    launcher = tmp_path / "ki-dev"
    launcher.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(launcher, target_is_directory=True)
    result = overlay(
        ("app", mount(bind("/src/app", "/workspace/app"))),
        ("ki-dev", mount(bind(str(alias), "/workspace/ki-dev"))),
        launcher=launcher,
    )
    assert result["volumes"] == [
        {
            "type": "bind",
            "source": str(launcher / "docker/agent-settings/access"),
            "target": "/workspace/ki-dev/docker/agent-settings/access",
            "read_only": True,
            "bind": {"create_host_path": False},
        }
    ]


def test_repo_below_workspace_subfolder_is_no_repo_target():
    result = overlay(
        (
            "app",
            mount(
                bind("/src/app", "/workspace/app"),
                bind("/src/cache", "/workspace/app/var"),
            ),
        ),
    )
    assert result["working_dir"] == "/workspace/app"
    assert result["volumes"] == []


@pytest.mark.parametrize("target", ["/workspace", "/workspace/"])
def test_workspace_itself_is_an_error(target):
    with pytest.raises(ContractError) as raised:
        overlay(("app", mount(bind("/src/app", target))))
    assert str(raised.value).startswith(
        "app.yaml: services.agent.volumes.0.target: /workspace selbst"
    )


def test_two_repo_targets_in_one_file():
    with pytest.raises(ContractError) as raised:
        overlay(
            (
                "app",
                mount(
                    bind("/src/a", "/workspace/a"),
                    bind("/src/b", "/workspace/b"),
                ),
            ),
        )
    assert str(raised.value).startswith(
        "app.yaml: services.agent.volumes.1.target: zweites Repo-Ziel"
    )


def test_same_repo_target_in_two_files():
    with pytest.raises(ContractError) as raised:
        overlay(
            ("a", mount(bind("/src/a", "/workspace/app"))),
            ("b", mount(bind("/src/b", "/workspace/app"))),
        )
    assert str(raised.value) == (
        "b.yaml: /workspace/app belegt schon a.yaml"
    )


@pytest.mark.parametrize(
    "document",
    [
        {},
        mount(bind("/src/app", "/app")),
        mount({"type": "volume", "target": "/workspace/x"}),
    ],
)
def test_first_file_without_repo_target(document):
    with pytest.raises(ContractError) as raised:
        overlay(
            ("first", document),
            ("app", mount(bind("/src/app", "/workspace/app"))),
        )
    assert str(raised.value).startswith(
        "first.yaml: kein Bind-Ziel unter /workspace/NAME"
    )


def test_later_file_without_repo_target_is_allowed():
    result = overlay(
        ("app", mount(bind("/src/app", "/workspace/app"))),
        ("extra", mount(bind("/src/x", "/opt/extra"))),
    )
    assert result["working_dir"] == "/workspace/app"


@pytest.mark.parametrize("repo", ["/app", "/workspace"])
def test_contract_repo_outside_workspace(repo):
    document = mount(
        bind("/src/app", "/workspace/app"),
        contract={"repo": repo, "deps": []},
    )
    with pytest.raises(ContractError) as raised:
        overlay(("app", document))
    assert str(raised.value) == (
        "app.yaml: x-ki-dev.repo: liegt nicht unter /workspace"
    )


def test_invalid_volume_names_field_path():
    document = mount({"type": "bind", "source": "/src/app"})
    with pytest.raises(ContractError) as raised:
        overlay(("app", document))
    assert str(raised.value) == (
        "app.yaml: services.agent.volumes.0: ungültig"
    )


def compose_available():
    if shutil.which("docker") is None:
        return False
    code, _, _ = local["docker"].run(
        args=["compose", "version"], retcode=None, timeout=30
    )
    return code == 0


def test_real_mount_file_through_load_mount_file(tmp_path):
    if not compose_available():
        pytest.skip("docker compose fehlt")
    source = tmp_path / "app"
    source.mkdir()
    mount_file = tmp_path / "app.yaml"
    mount_file.write_text(
        "services:\n  agent:\n    volumes:\n"
        f"      - type: bind\n        source: {source}\n"
        "        target: /workspace/app/\n"
    )
    document = load_mount_file(mount_file, tmp_path)
    result = workspace_overlay([(mount_file, document)], source)
    assert result["working_dir"] == "/workspace/app"
    assert result["volumes"][0]["target"] == (
        "/workspace/app/docker/agent-settings/access"
    )
