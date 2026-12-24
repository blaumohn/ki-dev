"""Rolle mit Arbeitsordner: Roh-Sitzungen des Hosts nur lesend, die
eigene Claude-Sitzung bleibt schreibbar
(ki_dev.agent_session_mounts)."""

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest
from plumbum import local

from ki_dev.agent_image_sources import image_tag
from ki_dev.agent_session_mounts import claude_project_name, main
from tests.test_agent_container import ROOT, _worktree, compose_files
from tests.test_agent_container import sandbox as sandbox
from tests.test_agent_container_docker import (
    docker_ready,
    docker_requested,
)

# Beleg aus dem Auftrag (ki-dev-ablauf-6bub.3.1).
WORKDIR = (
    "/Users/usr2/edv/werk/ki-dev-verwalter/.local/var/verwalter"
    "/ebene/bau-m6bub3"
)
ENCODED = (
    "-Users-usr2-edv-werk-ki-dev-verwalter--local-var-verwalter"
    "-ebene-bau-m6bub3"
)


def overlay_of(capsys, *argv):
    assert main([*map(str, argv)]) == 0
    return json.loads(capsys.readouterr().out)["services"]["agent"]


def volumes_by_target(agent):
    return {volume["target"]: volume for volume in agent["volumes"]}


def make_roots(auth, *roots):
    for root in roots:
        (auth / root).mkdir(parents=True)
    return auth


def test_project_name_follows_the_claude_cli():
    assert claude_project_name(WORKDIR) == ENCODED


def test_roots_are_read_only_and_only_own_project_writable(
    tmp_path, capsys,
):
    auth = make_roots(tmp_path, ".claude/projects", ".codex/sessions")
    volumes = volumes_by_target(overlay_of(capsys, auth, WORKDIR))
    assert volumes == {
        "/home/agent/.claude/projects": {
            "type": "bind", "source": str(auth / ".claude/projects"),
            "target": "/home/agent/.claude/projects",
            "bind": {"create_host_path": False}, "read_only": True,
        },
        "/home/agent/.codex/sessions": {
            "type": "bind", "source": str(auth / ".codex/sessions"),
            "target": "/home/agent/.codex/sessions",
            "bind": {"create_host_path": False}, "read_only": True,
        },
        f"/home/agent/.claude/projects/{ENCODED}": {
            "type": "bind",
            "source": str(auth / ".claude/projects" / ENCODED),
            "target": f"/home/agent/.claude/projects/{ENCODED}",
            "bind": {"create_host_path": False},
        },
    }


def test_writable_sources_name_only_the_own_project(tmp_path, capsys):
    auth = make_roots(tmp_path, ".claude/projects", ".codex/sessions")
    assert main(["--writable-sources", str(auth), WORKDIR]) == 0
    assert capsys.readouterr().out.splitlines() == [
        str(auth / ".claude/projects" / ENCODED),
    ]


@pytest.mark.parametrize("missing, kept", [
    (".claude/projects", {"/home/agent/.codex/sessions"}),
    (".codex/sessions", {
        "/home/agent/.claude/projects",
        f"/home/agent/.claude/projects/{ENCODED}",
    }),
])
def test_missing_root_gets_no_mount(tmp_path, capsys, missing, kept):
    roots = {".claude/projects", ".codex/sessions"} - {missing}
    auth = make_roots(tmp_path, *roots)
    agent = overlay_of(capsys, auth, WORKDIR)
    assert set(volumes_by_target(agent)) == kept
    assert not (auth / missing).exists()


def test_root_that_is_no_folder_stops(tmp_path, capsys):
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude/projects").write_text("")
    assert main([str(tmp_path), WORKDIR]) == 2
    assert capsys.readouterr().err == (
        "agent-container: Sitzungswurzel ist kein Ordner: "
        f"{tmp_path / '.claude/projects'}\n"
    )


@pytest.mark.parametrize("workdir", ["rel/bau", "/a/../bau", "/a/./b/"])
def test_invalid_workdir_names_only_the_path(tmp_path, capsys, workdir):
    make_roots(tmp_path, ".claude/projects")
    assert main([str(tmp_path), workdir]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == (
        "agent-container: Arbeitsordner ist kein absoluter, "
        f"normalisierter Pfad: {workdir}\n"
    )


def test_dollar_in_paths_stays_literal_for_compose(tmp_path, capsys):
    auth = make_roots(tmp_path / "a$b", ".claude/projects")
    volumes = overlay_of(capsys, auth, "/w/$x")["volumes"]
    assert [volume["source"] for volume in volumes] == [
        str(auth / ".claude/projects").replace("$", "$$"),
        str(auth / ".claude/projects/-w--x").replace("$", "$$"),
    ]


# Launcher in der Sandbox


def session_overlays(args):
    return [path for path in compose_files(args)
            if Path(path).name.startswith("sessions-")]


@pytest.fixture
def host(sandbox, tmp_path):
    make_roots(sandbox.auth, ".claude/projects", ".codex/sessions")
    _, worktree = _worktree(tmp_path)
    return sandbox, worktree


def started_overlay(sandbox):
    [overlay] = session_overlays(sandbox.logged("args"))
    return json.loads(Path(overlay).read_text())


def test_workdir_run_uses_overlay_and_creates_own_project(host):
    sandbox, worktree = host
    sandbox.run("--workdir", str(worktree), "run", "true")
    agent = started_overlay(sandbox)["services"]["agent"]
    own = sandbox.auth / ".claude/projects" / claude_project_name(
        str(worktree)
    )
    assert own.is_dir()
    writable = [volume["source"] for volume in agent["volumes"]
                if not volume.get("read_only")]
    assert writable == [str(own)]


def test_readonly_workdir_gets_the_same_overlay(host):
    sandbox, worktree = host
    sandbox.run("--workdir", str(worktree), "run", "true")
    writable = started_overlay(sandbox)
    sandbox.run(
        "--workdir", str(worktree), "--workdir-readonly", "run", "true",
    )
    assert started_overlay(sandbox) == writable


def test_missing_projects_root_is_not_created(host):
    sandbox, worktree = host
    shutil.rmtree(sandbox.auth / ".claude/projects")
    sandbox.run("--workdir", str(worktree), "run", "true")
    targets = {volume["target"] for volume in started_overlay(sandbox)[
        "services"]["agent"]["volumes"]}
    assert targets == {"/home/agent/.codex/sessions"}
    assert not (sandbox.auth / ".claude/projects").exists()


def test_failed_overlay_stops_before_docker(host):
    sandbox, worktree = host
    shutil.rmtree(sandbox.auth / ".codex/sessions")
    (sandbox.auth / ".codex/sessions").write_text("")
    _, _, stderr = sandbox.run(
        "--workdir", str(worktree), "run", "true", retcode=2,
    )
    assert "Sitzungswurzel ist kein Ordner" in stderr
    assert not (sandbox.log / "args").exists()


@pytest.mark.parametrize("options", [
    ["--workdir", "WT", "shell"],
    ["--empty-workdir", "LEER", "run", "true"],
    ["-m", "devkit", "run", "true"],
])
def test_other_modes_get_no_session_overlay(host, tmp_path, options):
    sandbox, worktree = host
    empty = tmp_path / "leer"
    empty.mkdir()
    names = {"WT": str(worktree), "LEER": str(empty)}
    sandbox.run(*(names.get(arg, arg) for arg in options))
    assert session_overlays(sandbox.logged("args")) == []
    assert list((sandbox.auth / ".claude/projects").iterdir()) == []


def test_stale_session_overlays_are_removed(host):
    sandbox, worktree = host
    overlay_dir = sandbox.cache / "agent-container/compose"
    overlay_dir.mkdir(parents=True)
    stale = overlay_dir / "sessions-999999.json"
    stale.write_text("{}")
    sandbox.run("--workdir", str(worktree), "run", "true")
    assert not stale.exists()


# Docker: fremde Sitzungen lesen ja, ändern nein

FOREIGN = {
    ".claude/projects/-fremd/s1.jsonl": b'{"fremd": "claude"}\n',
    ".codex/sessions/2026/12/24/rollout-1.jsonl":
        b'{"fremd": "codex"}\n',
}
# Jede Probe meldet "erfolg NAME" oder "fehler NAME: STDERR".
SESSION_CHECKS = """
probe() {
  name="$1"; shift
  if out="$("$@" 2>&1)"; then echo "erfolg $name"
  else echo "fehler $name: $out"; fi
}
c=~/.claude/projects/-fremd/s1.jsonl
x=~/.codex/sessions/2026/12/24/rollout-1.jsonl
probe lesen-claude cat "$c"
probe lesen-codex cat "$x"
probe schreiben-claude sh -c 'echo x >> "$1"' sh "$c"
probe schreiben-codex sh -c 'echo x >> "$1"' sh "$x"
probe anlegen-claude touch ~/.claude/projects/-fremd/neu.jsonl
probe anlegen-codex touch ~/.codex/sessions/neu.jsonl
probe loeschen-claude rm -f "$c"
probe loeschen-codex rm -f "$x"
own=~/.claude/projects/"$1"/eigen.jsonl
probe eigen sh -c 'echo eigen > "$1"' sh "$own"
exit 0
"""
DENIED = ("schreiben", "anlegen", "loeschen")


@pytest.mark.docker
def test_workdir_container_reads_but_cannot_change_foreign_sessions(
    request,
):
    if not docker_ready():
        reason = f"Docker, Image {image_tag()} oder CLI-Anmeldung fehlt"
        if docker_requested(request.config):
            pytest.fail(reason)
        pytest.skip(reason)
    base = ROOT / ".local/pytest-docker"
    base.mkdir(parents=True, exist_ok=True)
    checkout = Path(tempfile.mkdtemp(dir=base))
    try:
        auth = checkout / "auth"
        for name, content in FOREIGN.items():
            (auth / name).parent.mkdir(parents=True, exist_ok=True)
            (auth / name).write_bytes(content)
        (auth / ".gemini").mkdir()
        _, worktree = _worktree(checkout)
        stdout = run_in_workdir_container(checkout, auth, worktree)
        project = auth / ".claude/projects" / claude_project_name(
            str(worktree)
        )
        lines = stdout.splitlines()
        assert "erfolg lesen-claude" in lines
        assert "erfolg lesen-codex" in lines
        for action in DENIED:
            for root in ("claude", "codex"):
                prefix = f"fehler {action}-{root}:"
                [line] = [line for line in lines
                          if line.startswith(prefix)]
                assert "Read-only file system" in line
        assert "erfolg eigen" in lines
        assert (project / "eigen.jsonl").read_bytes() == b"eigen\n"
        for name, content in FOREIGN.items():
            assert (auth / name).read_bytes() == content
        assert not (auth / ".claude/projects/-fremd/neu.jsonl").exists()
        assert not (auth / ".codex/sessions/neu.jsonl").exists()
    finally:
        shutil.rmtree(checkout)


def run_in_workdir_container(checkout, auth, worktree):
    """SESSION_CHECKS in einem --workdir-Container einer Kopie des
    Checkouts mit dem Anmelde-Home ``auth``."""
    repo = checkout / "ki-dev"
    repo.mkdir()
    for name in ("compose.yaml", "compose.fresh.yaml",
                 "compose.workdir.yaml", "compose.transcripts.yaml",
                 "pyproject.toml"):
        shutil.copy(ROOT / name, repo)
    for name in ("scripts", "src/ki_dev", "docker/agent-settings"):
        shutil.copytree(ROOT / name, repo / name)
    python = repo / ".venv/bin/python"
    python.parent.mkdir(parents=True)
    python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    python.chmod(0o755)
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("KI_DEV_")}
    env["KI_DEV_AGENT_IMAGE"] = image_tag()
    env["KI_DEV_AGENT_AUTH_HOME"] = str(auth)
    env["XDG_CACHE_HOME"] = str(checkout / "cache")
    script = local[str(repo / "scripts/agent-container")]
    project = claude_project_name(str(worktree))
    with local.env(**env), local.cwd(repo):
        _, stdout, _ = script.run(
            args=["--workdir", str(worktree), "run", "sh", "-c",
                  SESSION_CHECKS, "sitzungen", project],
            retcode=0, timeout=300,
        )
    return stdout
