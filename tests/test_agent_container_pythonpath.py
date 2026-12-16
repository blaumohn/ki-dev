"""Python-Importpfad und ki_dev des Launchers im Worktree-Modus."""
# ruff: noqa: F811

import shutil
import sys

import pytest
from plumbum import local

from tests.test_agent_container import (  # noqa: F401
    ROOT,
    _worktree,
    sandbox,
)
from tests.test_setup_runtime_versions import SECOND, installed_sandbox

MOUNT = "/opt/ki-dev/ki_dev"


def _env_values(args):
    return [args[i + 1] for i, arg in enumerate(args) if arg == "-e"]


@pytest.mark.parametrize("has_src", [True, False])
def test_workdir_pythonpath_argument(sandbox, tmp_path, has_src):
    _, workdir = _worktree(tmp_path)
    if has_src:
        (workdir / "src").mkdir()
    sandbox.run("--workdir", str(workdir), "run", "true")
    pythonpaths = [arg for arg in _env_values(sandbox.logged("args"))
                   if arg.startswith("PYTHONPATH=")]
    expected = (f"{workdir}/src:/opt/ki-dev" if has_src
                else "/opt/ki-dev")
    assert pythonpaths == [f"PYTHONPATH={expected}"]


def test_workdir_pythonpath_with_spaces_is_one_argument(
    sandbox, tmp_path
):
    parent = tmp_path / "mit leerzeichen"
    parent.mkdir()
    _, workdir = _worktree(parent)
    (workdir / "src").mkdir()
    sandbox.run("--workdir", str(workdir), "run", "true")
    args = sandbox.logged("args")
    assignment = f"PYTHONPATH={workdir}/src:/opt/ki-dev"
    assert args[args.index(assignment) - 1] == "-e"


def test_caller_pythonpath_still_comes_last(sandbox, tmp_path):
    _, workdir = _worktree(tmp_path)
    sandbox.run(
        "--workdir", str(workdir), "--env", "PYTHONPATH", "run", "true",
        env={"PYTHONPATH": "/eigen"},
    )
    assert _env_values(sandbox.logged("args"))[-1:] == ["PYTHONPATH"]
    assert "PYTHONPATH=/opt/ki-dev" in sandbox.logged("args")


def test_checkout_launcher_binds_its_package_read_only(
    sandbox, tmp_path
):
    _, workdir = _worktree(tmp_path)
    sandbox.run("--workdir", str(workdir), "run", "true")
    args = sandbox.logged("args")
    package = sandbox.repo.resolve() / "src/ki_dev"
    assert args[args.index(f"{package}:{MOUNT}:ro") - 1] == "-v"


def test_checkout_launcher_without_package_stops_before_docker(
    sandbox, tmp_path
):
    _, workdir = _worktree(tmp_path)
    shutil.rmtree(sandbox.repo / "src/ki_dev")
    code, _, stderr = sandbox.run(
        "--workdir", str(workdir), "run", "true", retcode=None
    )
    assert code != 0
    assert f"{sandbox.repo.resolve()}/src/ki_dev" in stderr
    assert not (sandbox.log / "args").exists()
    assert not (sandbox.log / "image-calls").exists()


def test_package_named_by_the_run_is_bound(sandbox, tmp_path):
    _, workdir = _worktree(tmp_path)
    package = tmp_path / "lauf/src/ki_dev"
    package.mkdir(parents=True)
    shutil.copy(ROOT / "pyproject.toml", tmp_path / "lauf")
    sandbox.run(
        "--workdir", str(workdir), "run", "true",
        env={"KI_DEV_AGENT_PACKAGE": str(package)},
    )
    args = sandbox.logged("args")
    assert args[args.index(f"{package}:{MOUNT}:ro") - 1] == "-v"
    own = f"{sandbox.repo.resolve()}/src/ki_dev:"
    assert not any(arg.startswith(own) for arg in args)


def test_missing_package_named_by_the_run_stops_before_docker(
    sandbox, tmp_path
):
    _, workdir = _worktree(tmp_path)
    package = tmp_path / "fehlt/ki_dev"
    code, _, stderr = sandbox.run(
        "--workdir", str(workdir), "run", "true", retcode=None,
        env={"KI_DEV_AGENT_PACKAGE": str(package)},
    )
    assert code != 0
    assert str(package) in stderr
    assert not (sandbox.log / "args").exists()
    assert not (sandbox.log / "image-calls").exists()


def _site_packages(data, *pythons):
    """Genau die Pakete ``pythons``; installed_sandbox legt 3.12 an."""
    lib = data / f"versions/{SECOND}/venv/lib"
    shutil.rmtree(lib / "python3.12")
    packages = [
        lib / python / "site-packages/ki_dev" for python in pythons
    ]
    for package in packages:
        package.mkdir(parents=True)
    return packages


@pytest.mark.parametrize("workdir_args", [True, False])
def test_installed_launcher_binds_package_of_its_venv(
    tmp_path, workdir_args
):
    """Mit passendem Label (ki-dev.deps gleich agent-deps)."""
    box, data = installed_sandbox(tmp_path)
    [package] = _site_packages(data, "python3.12")
    _, workdir = _worktree(tmp_path)
    options = (["--workdir", str(workdir)] if workdir_args
               else ["-m", "devkit"])
    box.run(*options, "run", "true")
    args = box.logged("args")
    assert args[args.index(f"{package}:{MOUNT}:ro") - 1] == "-v"


@pytest.mark.parametrize(
    "pythons", [(), ("python3.12", "python3.13")]
)
def test_installed_launcher_needs_exactly_one_package(
    tmp_path, pythons
):
    box, data = installed_sandbox(tmp_path)
    _site_packages(data, *pythons)
    _, workdir = _worktree(tmp_path)
    code, _, stderr = box.run(
        "--workdir", str(workdir), "run", "true", retcode=None
    )
    assert code != 0
    searched = (f"{data}/versions/{SECOND}/venv/lib/python*"
                "/site-packages/ki_dev")
    assert searched in stderr
    assert not (box.log / "args").exists()
    assert not (box.log / "image-calls").exists()


def _child_origin(tmp_path, pythonpath):
    """Lädt ki_dev mit dem Importpfad des Containers; eine ältere Kopie
    liegt wie im venv-Volume über eine .pth-Datei in site-packages."""
    old = tmp_path / "old"
    (old / "ki_dev").mkdir(parents=True)
    (old / "ki_dev/__init__.py").write_text("origin = 'old'\n")
    site = tmp_path / "site-packages"
    site.mkdir()
    (site / "old.pth").write_text(f"{old}\n")
    mount = tmp_path / "opt-ki-dev"
    (mount / "ki_dev").mkdir(parents=True)
    (mount / "ki_dev/__init__.py").write_text("origin = 'launcher'\n")
    code = (
        "import site, sys; site.addsitedir(sys.argv[1]); "
        "import ki_dev; print(ki_dev.origin); "
        "print(sys.argv[2] in sys.path)"
    )
    pythonpath = pythonpath.replace("/opt/ki-dev", str(mount))
    with local.cwd(tmp_path), local.env(PYTHONPATH=pythonpath):
        _, stdout, _ = local[sys.executable].run(
            args=["-c", code, str(site), str(old)],
            retcode=0, timeout=10,
        )
    return stdout.splitlines()


@pytest.mark.parametrize(
    ("has_package", "origin"),
    [(True, "workdir"), (False, "launcher")],
)
def test_child_import_prefers_workdir_then_launcher_to_old_pth(
    sandbox, tmp_path, has_package, origin
):
    _, workdir = _worktree(tmp_path)
    if has_package:
        current = workdir / "src/ki_dev"
        current.mkdir(parents=True)
        (current / "__init__.py").write_text("origin = 'workdir'\n")
        shutil.copy(ROOT / "pyproject.toml", workdir)
    sandbox.run("--workdir", str(workdir), "run", "true")
    assignment = next(
        arg for arg in sandbox.logged("args")
        if arg.startswith("PYTHONPATH=")
    )
    pythonpath = assignment.split("=", 1)[1]
    assert _child_origin(tmp_path, pythonpath) == [origin, "True"]


def test_launcher_binds_its_package_without_workdir(sandbox):
    sandbox.run("-m", "devkit", "run", "true")
    args = sandbox.logged("args")
    package = sandbox.repo.resolve() / "src/ki_dev"
    assert args[args.index(f"{package}:{MOUNT}:ro") - 1] == "-v"
    assert _env_values(args).count("PYTHONPATH=/opt/ki-dev") == 1
    assert not any(arg.endswith(":/opt/ki-dev/ki_dev") for arg in args)
