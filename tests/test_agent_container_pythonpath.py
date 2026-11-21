"""Python-Importpfad im Worktree-Modus des Agent-Containers."""

import sys

import pytest
from plumbum import local

from tests.test_agent_container import _worktree

pytest_plugins = ["tests.test_agent_container"]


@pytest.mark.parametrize("has_src", [True, False])
def test_workdir_pythonpath_argument(sandbox, tmp_path, has_src):
    _, workdir = _worktree(tmp_path)
    if has_src:
        (workdir / "src").mkdir()
    sandbox.run("--workdir", str(workdir), "run", "true")
    args = sandbox.logged("args")
    env_args = [args[i + 1] for i, arg in enumerate(args)
                if arg == "-e"]
    pythonpaths = [arg for arg in env_args
                   if arg.startswith("PYTHONPATH=")]
    expected = [f"PYTHONPATH={workdir}/src"] if has_src else []
    assert pythonpaths == expected


def test_workdir_pythonpath_with_spaces_is_one_argument(
    sandbox, tmp_path
):
    parent = tmp_path / "mit leerzeichen"
    parent.mkdir()
    _, workdir = _worktree(parent)
    (workdir / "src").mkdir()
    sandbox.run("--workdir", str(workdir), "run", "true")
    args = sandbox.logged("args")
    assert args[args.index(f"PYTHONPATH={workdir}/src") - 1] == "-e"


def test_child_import_prefers_workdir_to_old_pth(sandbox, tmp_path):
    _, workdir = _worktree(tmp_path)
    current = workdir / "src/ki_dev"
    current.mkdir(parents=True)
    (current / "__init__.py").write_text("origin = 'workdir'\n")
    old = tmp_path / "old"
    (old / "ki_dev").mkdir(parents=True)
    (old / "ki_dev/__init__.py").write_text("origin = 'old'\n")
    site = tmp_path / "site-packages"
    site.mkdir()
    (site / "old.pth").write_text(f"{old}\n")
    sandbox.run("--workdir", str(workdir), "run", "true")
    assignment = next(
        arg for arg in sandbox.logged("args")
        if arg.startswith("PYTHONPATH=")
    )
    code = (
        "import site, sys; site.addsitedir(sys.argv[1]); "
        "import ki_dev; print(ki_dev.origin); "
        "print(sys.argv[2] in sys.path)"
    )
    pythonpath = assignment.split("=", 1)[1]
    with local.cwd(tmp_path), local.env(PYTHONPATH=pythonpath):
        _, stdout, _ = local[sys.executable].run(
            args=["-c", code, str(site), str(old)],
            retcode=0, timeout=10,
        )
    assert stdout.splitlines() == ["workdir", "True"]
