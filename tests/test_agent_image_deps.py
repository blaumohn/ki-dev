"""``agent_image_sources deps PACKAGE``: Abhängigkeits-Hash."""

import sys
from pathlib import Path

import pytest
from plumbum import local

from ki_dev.runtime_version import write_marker
from tests.agent_container_fakes import deps_label

ROOT = Path(__file__).resolve().parents[1]
VERSION = "20261128T120000000000Z-abcdef012345"
DIGEST = "a" * 64


def _deps(package):
    with local.env(PYTHONPATH=str(ROOT / "src")):
        return local[sys.executable].run(
            args=["-m", "ki_dev.agent_image_sources", "deps",
                  str(package)],
            retcode=None, timeout=30,
        )


def _installed(tmp_path, agent_deps=DIGEST + "\n", marker=True):
    root = tmp_path / "versions" / VERSION
    package = root / "venv/lib/python3.12/site-packages/ki_dev"
    package.mkdir(parents=True)
    if marker:
        write_marker(root, "abcdef012345", False)
    if agent_deps is not None:
        (root / "agent-deps").write_text(agent_deps)
    return root, package


def _assert_error(result, path):
    code, stdout, stderr = result
    assert code == 1
    assert stdout == ""
    assert stderr.startswith("agent_image_sources: ")
    assert str(path) in stderr
    assert "Traceback" not in stderr


def test_checkout_digest_comes_from_its_pyproject():
    code, stdout, _ = _deps(ROOT / "src/ki_dev")
    assert code == 0
    assert stdout == deps_label(ROOT / "pyproject.toml") + "\n"


@pytest.mark.parametrize("content", [DIGEST + "\n", DIGEST])
def test_installed_version_reads_its_agent_deps(tmp_path, content):
    _, package = _installed(tmp_path, content)
    assert _deps(package)[:2] == (0, DIGEST + "\n")


def test_invalid_pyproject_names_its_path(tmp_path):
    (tmp_path / "pyproject.toml").write_text("[project]\n")
    (tmp_path / "src/ki_dev").mkdir(parents=True)
    _assert_error(_deps(tmp_path / "src/ki_dev"), tmp_path)


def test_without_pyproject_and_marker_names_the_package(tmp_path):
    _, package = _installed(tmp_path, marker=False)
    _assert_error(_deps(package), package)


def test_invalid_marker_names_the_version(tmp_path):
    root, package = _installed(tmp_path)
    (root / "runtime.json").write_text("{")
    _assert_error(_deps(package), root)


def test_missing_agent_deps_names_the_file(tmp_path):
    root, package = _installed(tmp_path, agent_deps=None)
    _assert_error(_deps(package), root / "agent-deps")


@pytest.mark.parametrize(
    "content",
    ["", "abc\n", DIGEST.upper(), DIGEST + "\n\n", f" {DIGEST}",
     DIGEST + "0"],
)
def test_invalid_agent_deps_names_the_file(tmp_path, content):
    root, package = _installed(tmp_path, content)
    _, _, stderr = result = _deps(package)
    _assert_error(result, root / "agent-deps")
    assert DIGEST not in stderr


def test_short_path_without_pyproject_is_an_error(tmp_path):
    package = tmp_path / "ki_dev"
    package.mkdir()
    _assert_error(_deps(package), package)
    _assert_error(_deps("/ki_dev"), "/ki_dev")


def test_usage_names_deps():
    with local.env(PYTHONPATH=str(ROOT / "src")):
        code, _, stderr = local[sys.executable].run(
            args=["-m", "ki_dev.agent_image_sources", "deps"],
            retcode=None, timeout=30,
        )
    assert code == 1
    assert "deps PACKAGE" in stderr
