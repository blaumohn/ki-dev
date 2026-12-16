"""Beads-Einbindung: kein Zugriff oder ausdrücklich gewählte Daten."""

import pytest

from tests.test_agent_container import _worktree
from tests.test_agent_container import sandbox as sandbox


def _mounts(sandbox):
    args = sandbox.logged("args")
    return [args[i + 1] for i, arg in enumerate(args) if arg == "-v"]


@pytest.mark.parametrize("main_checkout", [False, True])
def test_run_without_beads_mount(sandbox, tmp_path, main_checkout):
    main, worktree = _worktree(tmp_path)
    cwd = main if main_checkout else worktree
    sandbox.run("--workdir", str(cwd), "run", "claude", "-p")
    assert not any(".beads" in mount for mount in _mounts(sandbox))
    if main_checkout:
        args = sandbox.logged("args")
        assert args[args.index("--tmpfs") + 1] == f"{main}/.beads:ro"
    assert sandbox.logged("args")[-2:] == ["claude", "-p"]


@pytest.mark.parametrize("copy", [False, True])
def test_explicit_beads_source_is_writable(sandbox, tmp_path, copy):
    main, worktree = _worktree(tmp_path)
    source = tmp_path / "run/.beads" if copy else main / ".beads"
    source.mkdir(parents=True, exist_ok=True)
    sandbox.run(
        "--workdir",
        str(worktree),
        "--beads-source",
        str(source),
        "run",
        "true",
    )
    assert f"{source}:{main}/.beads" in _mounts(sandbox)
    assert f"{main}/.beads/hooks:{main}/.beads/hooks:ro" in _mounts(
        sandbox
    )


def test_beads_source_requires_workdir(sandbox, tmp_path):
    _, _, stderr = sandbox.run(
        "--beads-source",
        str(tmp_path),
        "run",
        "true",
        retcode=2,
    )
    assert "benötigt --workdir" in stderr
    assert not (sandbox.log / "args").exists()


def test_missing_beads_source_fails_before_start(sandbox, tmp_path):
    _, worktree = _worktree(tmp_path)
    _, _, stderr = sandbox.run(
        "--workdir",
        str(worktree),
        "--beads-source",
        str(tmp_path / "fehlt"),
        "run",
        "true",
        retcode=2,
    )
    assert "kein Beads-Verzeichnis" in stderr
    assert not (sandbox.log / "args").exists()


def test_shell_without_workdir_keeps_normal_mounts(sandbox):
    (sandbox.repo / ".beads").mkdir()
    sandbox.run("-m", "devkit", "shell")
    # Nur das ki_dev des Launchers, keine Beads-Einbindung.
    package = sandbox.repo.resolve() / "src/ki_dev"
    assert _mounts(sandbox) == [f"{package}:/opt/ki-dev/ki_dev:ro"]
    assert sandbox.logged("args")[-2:] == ["agent", "bash"]


def test_worktree_without_beads_still_starts(sandbox, tmp_path):
    main, worktree = _worktree(tmp_path)
    (main / ".beads/config.yaml").unlink()
    (main / ".beads/hooks").rmdir()
    (main / ".beads").rmdir()
    sandbox.run("--workdir", str(worktree), "run", "true")
    assert not any(".beads" in mount for mount in _mounts(sandbox))
