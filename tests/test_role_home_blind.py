"""Rolle mit ``worktree = "none"``: Der Launcher startet mit blindem
Home (frisches Home, keine Transkripte, nur Anmeldedateien, Claude-
Zustand ohne Projektverlauf)."""

import json
import os
import shutil
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

import pytest
from plumbum import local

from ki_dev.adapter.executors import ContainerProcess
from ki_dev.agent_blind_home import KEEP
from ki_dev.agent_image_sources import image_tag
from tests.container_probe import patch_container_run
from tests.test_agent_container import ROOT, _worktree, compose_files
from tests.test_agent_container import sandbox as sandbox
from tests.test_agent_container_docker import (
    docker_ready,
    docker_requested,
)
from tests.test_container_process import _result

STATE = {
    "projects": {"/w": {"lastSessionFirstPrompt": "geheim"}},
    "githubRepoPaths": {"o/r": ["/w"]},
    "oauthAccount": {"accountUuid": "u-1"},
}


@pytest.fixture
def host(sandbox, tmp_path):
    """Anmelde-Home mit Verlauf, Zustandsdatei und Transkriptordner."""
    (sandbox.auth / ".claude/projects").mkdir()
    (sandbox.auth / ".claude/history.jsonl").write_text("geheim\n")
    (sandbox.auth / ".claude/.credentials.json").write_text("{}")
    (sandbox.auth / ".claude.json").write_text(json.dumps(STATE))
    # Die Sandbox setzt HOME auf das Anmelde-Home.
    transcripts = sandbox.auth / ".local/share/ki-dev/transcripts"
    transcripts.mkdir(parents=True)
    empty = tmp_path / "leer"
    empty.mkdir()
    return sandbox, empty


def blind_overlays(args):
    return [path for path in compose_files(args)
            if Path(path).name.startswith("blind-")]


def masked_targets(overlay):
    agent = json.loads(Path(overlay).read_text())["services"]["agent"]
    return {
        *(entry.split(":", 1)[0] for entry in agent["tmpfs"]),
        *(entry["target"] for entry in agent["volumes"]),
    }


@pytest.mark.parametrize("fresh", [[], ["--fresh"]])
def test_empty_workdir_starts_with_fresh_home_and_overlay(host, fresh):
    sandbox, empty = host
    sandbox.run(*fresh, "--empty-workdir", str(empty), "run", "true")
    files = compose_files(sandbox.logged("args"))
    fresh_file = str(sandbox.repo / "compose.fresh.yaml")
    assert files.count(fresh_file) == 1
    [overlay] = blind_overlays(sandbox.logged("args"))
    assert files.index(fresh_file) < files.index(overlay)
    assert masked_targets(overlay) == {
        "/home/agent/.claude/projects",
        "/home/agent/.claude/history.jsonl",
    }


def test_empty_workdir_omits_transcripts(host):
    sandbox, empty = host
    sandbox.run(
        "--empty-workdir", str(empty), "run", "true",
        env={"KI_DEV_AGENT_TRANSCRIPTS": "/inherited"},
    )
    assert str(sandbox.repo / "compose.transcripts.yaml") not in (
        compose_files(sandbox.logged("args"))
    )
    assert sandbox.logged("transcripts") == ["<unset>"]


def test_empty_workdir_mounts_claude_state_without_history(host):
    sandbox, empty = host
    sandbox.run("--empty-workdir", str(empty), "run", "true")
    [copy] = sandbox.logged("claude")
    assert Path(copy).name.startswith("claude-state-")
    assert json.loads(Path(copy).read_text()) == {
        "oauthAccount": {"accountUuid": "u-1"},
    }
    assert Path(copy).stat().st_mode & 0o777 == 0o600
    host_state = sandbox.auth / ".claude.json"
    assert json.loads(host_state.read_text()) == STATE


def test_empty_workdir_without_claude_state_mounts_nothing(host):
    sandbox, empty = host
    (sandbox.auth / ".claude.json").unlink()
    sandbox.run("--empty-workdir", str(empty), "run", "true")
    assert sandbox.logged("claude") == ["<unset>"]


@pytest.mark.parametrize("options", [
    ["--workdir", "WT"], ["--workdir", "WT", "--workdir-readonly"],
    ["-m", "devkit"],
])
def test_other_modes_start_as_before(host, tmp_path, options):
    sandbox, _ = host
    _, worktree = _worktree(tmp_path)
    options = [str(worktree) if arg == "WT" else arg for arg in options]
    sandbox.run(*options, "run", "true")
    args = sandbox.logged("args")
    files = compose_files(args)
    assert blind_overlays(args) == []
    assert str(sandbox.repo / "compose.fresh.yaml") not in files
    assert str(sandbox.repo / "compose.transcripts.yaml") in files
    host_state = str(sandbox.auth / ".claude.json")
    assert sandbox.logged("claude") == [host_state]


@pytest.mark.parametrize("missing", [".claude", ".codex", ".gemini"])
def test_missing_login_folder_stops_before_docker(host, missing):
    sandbox, empty = host
    shutil.rmtree(sandbox.auth / missing)
    _, _, stderr = sandbox.run(
        "--empty-workdir", str(empty), "run", "true", retcode=1,
    )
    assert f"Missing {sandbox.auth / missing}; log in" in stderr
    assert not (sandbox.log / "args").exists()


def test_invalid_claude_state_stops_before_docker(host):
    sandbox, empty = host
    (sandbox.auth / ".claude.json").write_text('{"token": "geheim"')
    code, _, stderr = sandbox.run(
        "--empty-workdir", str(empty), "run", "true", retcode=None,
    )
    assert code != 0
    assert "kein gültiges JSON" in stderr
    assert "geheim" not in stderr
    assert not (sandbox.log / "args").exists()


def test_stale_blind_files_are_removed(host):
    sandbox, empty = host
    overlay_dir = sandbox.cache / "agent-container/compose"
    overlay_dir.mkdir(parents=True)
    stale = [overlay_dir / f"{prefix}-999999.json"
             for prefix in ("blind", "claude-state")]
    for path in stale:
        path.write_text("{}")
    sandbox.run("--empty-workdir", str(empty), "run", "true")
    assert not any(path.exists() for path in stale)


def test_real_launcher_with_empty_workdir_uses_overlay(
    host, tmp_path, monkeypatch,
):
    sandbox, _ = host
    _, worktree = _worktree(tmp_path)
    empty = tmp_path / "runs/r1/empty-workdir/op-00000001-1"
    empty.mkdir(parents=True)

    def launch(argv, **kwargs):
        sandbox.run(*argv[1:])
        return _result()

    patch_container_run(monkeypatch, launch)
    process = replace(
        ContainerProcess(
            sandbox.repo / "scripts/agent-container", "agent:test",
        ),
        empty_workdir=empty,
    )
    assert process(["true"], stdin="", cwd=worktree).exit_code == 0
    args = sandbox.logged("args")
    [overlay] = blind_overlays(args)
    history = "/home/agent/.claude/history.jsonl"
    assert history in masked_targets(overlay)
    fresh = str(sandbox.repo / "compose.fresh.yaml")
    assert fresh in compose_files(args)


# Jede nicht leere lesbare Datei unter den Anmeldeordnern, dazu Marken
# für Transkriptordner und Zustandsdatei.
BLIND_CHECKS = """
cd ~ && find .claude .codex .gemini -type f -readable -size +0 \
  -printf 'datei %p\\n' 2>/dev/null
test -e ~/.local/share/ki-dev/transcripts && echo transkripte
grep -qs '"projects"' /run/claude-host.json && echo projekte
for name in "$@"; do
  head -c1 "$HOME/$name" >/dev/null && echo "lesbar $name"
done
exit 0
"""


@pytest.mark.docker
def test_none_container_sees_only_login_files(request):
    home = Path.home()
    if not docker_ready():
        reason = f"Docker, Image {image_tag()} oder CLI-Anmeldung fehlt"
        if docker_requested(request.config):
            pytest.fail(reason)
        pytest.skip(reason)
    logins = [
        f"{folder}/{name}" for folder, names in KEEP.items()
        for name in sorted(names)
        if name.endswith(".json") and (home / folder / name).is_file()
    ]
    base = ROOT / ".local/pytest-docker"
    base.mkdir(parents=True, exist_ok=True)
    checkout = Path(tempfile.mkdtemp(dir=base))
    try:
        stdout = run_in_none_container(checkout, logins)
    finally:
        shutil.rmtree(checkout)
    lines = stdout.splitlines()
    for line in lines:
        if line.startswith("datei "):
            folder, _, name = line.removeprefix("datei ").partition("/")
            assert name in KEEP.get(folder, ()), line
    assert "transkripte" not in lines
    assert "projekte" not in lines
    assert [f"lesbar {name}" for name in logins] == [
        line for line in lines if line.startswith("lesbar ")
    ]
    # Belegt, dass der Scan lief: nicht leere Anmeldedateien erscheinen.
    for name in logins:
        if (home / name).stat().st_size > 0:
            assert f"datei {name}" in lines


def run_in_none_container(checkout, logins):
    """BLIND_CHECKS in einem --empty-workdir-Container einer Kopie
    des Checkouts; pyproject.toml liefert die Abhängigkeiten."""
    repo = checkout / "ki-dev"
    repo.mkdir()
    for name in ("compose.yaml", "compose.fresh.yaml",
                 "pyproject.toml"):
        shutil.copy(ROOT / name, repo)
    for name in ("scripts", "src/ki_dev", "docker/agent-settings"):
        shutil.copytree(ROOT / name, repo / name)
    python = repo / ".venv/bin/python"
    python.parent.mkdir(parents=True)
    python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    python.chmod(0o755)
    empty = checkout / "leer"
    empty.mkdir()
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("KI_DEV_")}
    env["KI_DEV_AGENT_IMAGE"] = image_tag()
    env["XDG_CACHE_HOME"] = str(checkout / "cache")
    script = local[str(repo / "scripts/agent-container")]
    with local.env(**env), local.cwd(repo):
        _, stdout, _ = script.run(
            args=["--empty-workdir", str(empty), "run", "sh", "-c",
                  BLIND_CHECKS, "blind", *logins],
            retcode=0, timeout=300,
        )
    return stdout
