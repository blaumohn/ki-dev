"""Beads im Lauf: Leserecht und Abbruch bei schreibbaren Mounts."""

import pytest

from tests.test_agent_container import _worktree
from tests.test_agent_container import sandbox as sandbox


def _mounts(sandbox):
    args = sandbox.logged("args")
    return [args[i + 1] for i, arg in enumerate(args) if arg == "-v"]


@pytest.mark.parametrize("main_checkout", [False, True])
def test_run_binds_beads_readonly(sandbox, tmp_path, main_checkout):
    main, worktree = _worktree(tmp_path)
    cwd = main if main_checkout else worktree
    sandbox.run("--workdir", str(cwd), "run", "claude", "-p")
    mounts = _mounts(sandbox)
    beads = main / ".beads"
    assert f"{beads}:{beads}:ro" in mounts
    assert all(mount.endswith(":ro") for mount in mounts
               if mount.startswith(f"{beads}:"))
    assert sandbox.logged("args")[-2:] == ["claude", "-p"]


@pytest.mark.parametrize("binding", [
    'bind_rw "$target_repo/.beads"',
    'run_args+=(-v "$target_repo/.beads:$target_repo/.beads:rw")',
    'bind_rw "$target_repo/.beads/dolt"',
    'run_args+=(-v "$target_repo/.beads:/alias")',
    'run_args+=(-v "$workdir:$target_repo/.beads/dolt")',
])
def test_writable_beads_binding_is_refused_before_start(
    sandbox, tmp_path, binding,
):
    main, worktree = _worktree(tmp_path)
    beads = main / ".beads"
    (beads / "dolt").mkdir()
    state = beads / "dolt/state"
    state.write_text("unverändert")
    before = {p.relative_to(beads): p.read_bytes()
              for p in beads.rglob("*") if p.is_file()}
    # Fehler im Argumentaufbau einspeisen; der echte Launcher muss ihn
    # vor dem Aufruf von Docker erkennen.
    helper = sandbox.repo / "scripts/lib/agent-container-workdir.sh"
    helper.write_text(helper.read_text().replace(
        '    bind_ro "$target_repo/.beads"',
        f'    bind_ro "$target_repo/.beads"\n    {binding}',
    ))
    _, _, stderr = sandbox.run(
        "--workdir", str(worktree), "run", "claude", "-p", retcode=2,
    )
    assert ".beads muss im ki-dev-Lauf schreibgeschützt" in stderr
    assert not (sandbox.log / "args").exists()
    assert {p.relative_to(beads): p.read_bytes()
            for p in beads.rglob("*") if p.is_file()} == before


def test_missing_readonly_binding_is_refused_before_start(
    sandbox, tmp_path,
):
    _, worktree = _worktree(tmp_path)
    helper = sandbox.repo / "scripts/lib/agent-container-workdir.sh"
    helper.write_text(helper.read_text().replace(
        '    bind_ro "$target_repo/.beads"\n', "",
    ))
    _, _, stderr = sandbox.run(
        "--workdir", str(worktree), "run", "true", retcode=2,
    )
    assert "schreibgeschützte .beads-Einbindung fehlt" in stderr
    assert not (sandbox.log / "args").exists()


def test_shell_without_workdir_keeps_normal_mounts(sandbox):
    (sandbox.repo / ".beads").mkdir()
    sandbox.run("shell")
    assert _mounts(sandbox) == []
    assert sandbox.logged("args")[-2:] == ["agent", "bash"]


def test_worktree_without_beads_still_starts(sandbox, tmp_path):
    main, worktree = _worktree(tmp_path)
    (main / ".beads/config.yaml").unlink()
    (main / ".beads/hooks").rmdir()
    (main / ".beads").rmdir()
    sandbox.run("--workdir", str(worktree), "run", "true")
    assert not any(".beads" in mount for mount in _mounts(sandbox))
