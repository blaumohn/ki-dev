"""Versionen nebeneinander: Neubau, Rückfall, Migration, Launcher.

Die Launcher-Tests mit zwei installierten Versionen stehen hier, weil
tests/test_agent_container.py über 400 Zeilen nicht wachsen darf.
"""

import re
import shlex
import shutil
from pathlib import Path

from plumbum import local

from ki_dev.runtime_version import ID_PATTERN, write_marker
from tests.test_agent_container import FAKE_DOCKER, Sandbox
from tests.test_setup_runtime import ROOT, current, git, project, setup

__all__ = ["project"]


def snapshot(root):
    """Bytes jeder Datei und Ziel jedes Verweises unter ``root``."""
    return {
        str(path.relative_to(root)): (
            path.readlink() if path.is_symlink() else path.read_bytes()
        )
        for path in sorted(root.rglob("*"))
        if path.is_symlink() or path.is_file()
    }


def fallback_command(stdout):
    lines = [
        line for line in stdout.splitlines() if "Rückfall: " in line
    ]
    assert len(lines) == 1, stdout
    return shlex.split(lines[0].split("Rückfall: ", 1)[1])


def test_second_build_adds_version_and_offers_fallback(
    project, tmp_path
):
    user_dir = tmp_path / "user"
    data = user_dir / ".local/share/ki-dev"
    link = local[str(user_dir / ".local/bin/ki-dev")]
    code, stdout, error = setup(project, user_dir)
    assert code == 0, error
    assert "Rückfall" not in stdout
    first = current(data)
    head = git(project, "rev-parse", "HEAD").strip()
    assert re.fullmatch(ID_PATTERN, first.name)
    assert first.name.endswith(f"Z-{head[:12]}")
    before = snapshot(first)
    (project / "ki_dev/__init__.py").write_text('VALUE = "second"\n')
    code, stdout, error = setup(project, user_dir)
    assert code == 0, error
    second = current(data)
    assert second != first
    assert second.parent == (data / "versions").resolve()
    assert first.parent == second.parent
    assert second.name.endswith(f"Z-{head[:12]}-dirty")
    assert re.fullmatch(ID_PATTERN, second.name)
    assert snapshot(first) == before
    assert link().strip() == "second"
    venv = data / f"versions/{second.name}/venv"
    entry = (venv / "bin/ki-dev").read_text()
    assert str(venv / "bin/python") in entry
    assert "current" not in entry
    program, *args = fallback_command(stdout)
    local[program](*args)
    assert current(data) == first
    assert link().strip() == "first"


def test_legacy_link_is_migrated_and_legacy_kept(project, tmp_path):
    user_dir = tmp_path / "user"
    data = user_dir / ".local/share/ki-dev"
    for name in ("venv/bin/ki-dev", "agent-container/scripts/x"):
        (data / name).parent.mkdir(parents=True)
        (data / name).write_text("alt\n")
    names = ("venv", "agent-container")
    legacy = {name: snapshot(data / name) for name in names}
    link = user_dir / ".local/bin/ki-dev"
    link.parent.mkdir(parents=True)
    link.symlink_to(data / "venv/bin/ki-dev")
    code, stdout, error = setup(project, user_dir)
    assert code == 0, error
    assert link.readlink() == data / "current/venv/bin/ki-dev"
    assert local[str(link)]().strip() == "first"
    for name, files in legacy.items():
        assert snapshot(data / name) == files
    assert (
        f"Altbestand {data}/venv und {data}/agent-container kann von "
        "Hand entfernt werden, sobald kein alter Prozess mehr läuft."
    ) in stdout


def test_failed_build_removes_unfinished_version(project, tmp_path):
    user_dir = tmp_path / "user"
    data = user_dir / ".local/share/ki-dev"
    link = user_dir / ".local/bin/ki-dev"
    code, _, error = setup(project, user_dir)
    assert code == 0, error
    first = current(data)
    (project / "backend.py").write_text(
        "def build_wheel(*args, **kwargs):\n"
        "    raise RuntimeError('kaputt')\n"
    )
    code, _, _ = setup(project, user_dir)
    assert code != 0
    versions = data / "versions"
    assert [path.name for path in versions.iterdir()] == [first.name]
    assert current(data) == first
    assert link.readlink() == data / "current/venv/bin/ki-dev"


def test_without_git_stops_before_any_change(project, tmp_path):
    shutil.rmtree(project / ".git")
    user_dir = tmp_path / "user"
    code, _, error = setup(project, user_dir)
    assert code != 0
    assert "kein Git-Arbeitsbaum" in error
    assert not (user_dir / ".local").exists()


SUSPENDED = (
    "Bereinigung ausgesetzt: DATA/runs-dirs fehlt; vorhandene "
    "Laufordner eintragen (leere Datei: keine)"
)


def three_builds(project, user_dir):
    """Drei Bauten; liefert Versionsordner und Ausgabe des dritten."""
    built = []
    for _ in range(3):
        code, stdout, error = setup(project, user_dir)
        assert code == 0, error
        built.append(current(user_dir / ".local/share/ki-dev"))
    return built, stdout


def test_builds_without_runs_dirs_keep_all_versions(project, tmp_path):
    user_dir = tmp_path / "user"
    built, stdout = three_builds(project, user_dir)
    assert all(version.is_dir() for version in built)
    assert current(user_dir / ".local/share/ki-dev") == built[2]
    assert SUSPENDED in stdout.splitlines()


def test_builds_with_empty_runs_dirs_remove_oldest(project, tmp_path):
    user_dir = tmp_path / "user"
    data = user_dir / ".local/share/ki-dev"
    data.mkdir(parents=True)
    (data / "runs-dirs").write_text("")
    built, stdout = three_builds(project, user_dir)
    assert not built[0].exists()
    assert built[1].is_dir() and built[2].is_dir()
    assert current(data) == built[2]
    assert f"Bereinigt: {built[0].name}" in stdout.splitlines()
    assert SUSPENDED not in stdout


def test_failed_cleanup_activates_new_version(project, tmp_path):
    user_dir = tmp_path / "user"
    data = user_dir / ".local/share/ki-dev"
    for _ in range(2):
        assert setup(project, user_dir)[0] == 0
    first = sorted((data / "versions").iterdir())[0]
    previous = current(data)
    (data / "runs-dirs").write_text("relativ\n")
    code, stdout, error = setup(project, user_dir)
    # make meldet den Exitstatus des Skripts als Fehler 1.
    assert code != 0
    assert current(data) not in (first, previous)
    assert first.is_dir()
    lines = error.splitlines()
    assert (
        f"runtime_cleanup: {data}/runs-dirs:1: kein absoluter Pfad"
    ) in lines
    assert (
        "setup-runtime: Bereinigung fehlgeschlagen; neue Version ist "
        "aktiv."
    ) in lines
    assert "Error 1" in error
    assert "Installiert: " in stdout


FIRST = "20261128T120000000000Z-abcdef012345"
SECOND = "20261128T120000000001Z-abcdef012345"
DEPS = "d" * 64


def installed_sandbox(tmp_path):
    """Zwei Versionen wie aus setup-runtime, current auf der zweiten."""
    data = tmp_path / "data/ki-dev"
    for version_id in (FIRST, SECOND):
        root = data / "versions" / version_id
        target = root / "agent-container/scripts"
        target.mkdir(parents=True)
        shutil.copy(ROOT / "scripts/agent-container", target)
        shutil.copytree(ROOT / "scripts/lib", target / "lib")
        python = root / "venv/bin/python"
        python.parent.mkdir(parents=True)
        python.write_text(
            '#!/bin/sh\necho "$0 $*" >> "$FAKE_LOG/python"\n'
            'if [ "$*" = "-I -m ki_dev.tool_versions" ]; then\n'
            "  echo BD_COMMIT=pinned; exit 0\nfi\n"
            'case "$*" in "-I -m ki_dev.agent_image_sources deps "*)\n'
            f"  echo {DEPS}; exit 0 ;;\nesac\n"
            "echo ki-dev-agent:tag\n"
        )
        python.chmod(0o755)
        write_marker(root, "abcdef012345", False)
        (root / "venv/lib/python3.12/site-packages/ki_dev").mkdir(
            parents=True
        )
    (data / "current").symlink_to(f"versions/{SECOND}")
    box = Sandbox(
        data / "current/agent-container", tmp_path / "auth",
        tmp_path / "bin", tmp_path / "log", tmp_path / "config",
        tmp_path / "cache", tmp_path / "state",
    )
    for name in (".claude", ".codex", ".gemini"):
        (box.auth / name).mkdir(parents=True)
    box.log.mkdir()
    (box.log / "bd-commit").write_text("pinned\n")
    (box.log / "deps").write_text(DEPS)
    box.add_mount("devkit")
    marker = '> "$FAKE_LOG/cache"\n'
    volumes = (
        'echo "$KI_DEV_AGENT_HOME_VOLUME $KI_DEV_AGENT_VENV_VOLUME" '
        '> "$FAKE_LOG/volumes-used"\n'
    )
    body = FAKE_DOCKER.split("\n", 1)[1]
    box.add_executable(
        box.bin / "docker", body.replace(marker, marker + volumes)
    )
    return box, data.resolve()


def started(box):
    args = box.logged("args")
    project_name = args[args.index("-p") + 1]
    return project_name, box.logged("volumes-used")


def test_versions_share_volumes_and_compose_project(tmp_path):
    box, data = installed_sandbox(tmp_path)
    box.run("-m", "devkit", "run", "true")
    through_current = started(box)
    old = Sandbox(
        data / f"versions/{FIRST}/agent-container", box.auth, box.bin,
        box.log, box.config, box.cache, box.state,
    )
    old.run("-m", "devkit", "run", "true")
    owner = f"{data}/current/agent-container"
    key = (local["printf"]["%s", owner] | local["cksum"])().split()[0]
    assert started(old) == through_current == (
        f"ki-dev-agent-{key}",
        [f"ki-dev-agent-{key}-home ki-dev-agent-{key}-venv"],
    )
    record = box.state / f"ki-dev/agent-container/checkouts/{key}"
    assert record.read_text() == f"{owner}\n"


def test_host_python_of_version_through_current(tmp_path):
    box, data = installed_sandbox(tmp_path)
    box.run(
        "-m", "devkit", "run", "true", env={"KI_DEV_AGENT_IMAGE": ""}
    )
    calls = box.logged("python")
    python = f"{data}/versions/{SECOND}/venv/bin/python -I -m"
    package = data / f"versions/{SECOND}/venv/lib/python3.12"
    volumes = calls[3].split(" --", 1)
    assert [*calls[:3], volumes[0], *calls[4:]] == [
        f"{python} ki_dev.agent_image_sources image-tag",
        f"{python} ki_dev.tool_versions",
        f"{python} ki_dev.agent_image_sources deps "
        f"{package}/site-packages/ki_dev",
        f"{python} ki_dev.agent_dev_volumes",
        f"{python} ki_dev.xdg_paths",
    ]
    assert volumes[1].endswith(str(box.mounts / "devkit.yaml"))
    assert Path(calls[0].split()[0]).is_file()
