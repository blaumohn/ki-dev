"""Start prüft das Profil vor dem Image-Tag, ohne Docker."""

import json
import os
import re
import shutil
import subprocess
import sys

import pytest

from ki_dev.package_digest import PACKAGE_DIR
from ki_dev.runner import container as runner_container
from tests.test_runner_cli_package import invoke, profile, writing_mock
from tests.test_runner_cli_package import project as project
from tests.test_runner_cli_resume import start
from tests.test_runner_container import (
    VARIABLE,
    _container,
    _profile,
    _task,
)
from tests.test_runner_container import launched as launched
from tests.test_runner_container import launcher as launcher

TAG_PROBLEM = "/paket/ki_dev: ohne Image-Tag"
START_TIMEOUT_S = 120


@pytest.fixture
def copied_start(tmp_path, project, monkeypatch):
    """``start`` aus einer Kopie ohne Checkout und Runtime."""
    references = (tmp_path / "references").resolve()
    shutil.copytree(
        PACKAGE_DIR, references / "ki_dev",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    monkeypatch.delenv(VARIABLE, raising=False)

    def run(launcher):
        path = profile(tmp_path, project)
        _container(path, launcher)
        result = subprocess.run(
            [sys.executable, "-c",
             "from ki_dev.cli import main; main()",
             "-f", "implement", "start", "x-1", "--profile", str(path),
             "--runs-dir", str(tmp_path / "runs")],
            env={**os.environ, "PYTHONPATH": str(references)},
            cwd=tmp_path, capture_output=True, text=True,
            timeout=START_TIMEOUT_S, check=False,
        )
        return result, references / "ki_dev"

    return run


@pytest.fixture
def without_tag(monkeypatch):
    """Der Tag des laufenden Pakets ist nicht bestimmbar."""
    def fail():
        raise ValueError(TAG_PROBLEM)

    def apply():
        monkeypatch.delenv(VARIABLE, raising=False)
        monkeypatch.setattr(runner_container, "image_tag", fail)

    return apply


def test_copied_package_reports_missing_launcher(
    tmp_path, copied_start
):
    missing = tmp_path / "fehlt"
    result, _ = copied_start(missing)
    assert result.returncode == 2, result.stderr
    assert f"container.launcher: {missing} fehlt" in result.stderr
    assert "container.image" not in result.stderr
    assert "Runtime-Marker" not in result.stderr


def test_copied_package_names_way_out_for_unknown_tag(
    copied_start, launcher
):
    result, package = copied_start(launcher)
    assert result.returncode == 2, result.stderr
    assert (
        f"container.image: Image-Tag nicht bestimmbar: {package}: "
        in result.stderr
    )
    assert "[container] image" in result.stderr
    assert VARIABLE in result.stderr


def test_missing_reference_is_reported_before_unknown_tag(
    tmp_path, project, launcher, without_tag
):
    without_tag()
    path = _profile(tmp_path, project)
    references = [str(project), str(tmp_path / "fehlt")]
    with path.open("a") as stream:
        stream.write(f"references = {json.dumps(references)}\n")
    result = invoke(tmp_path, "start", "x-1", "--profile", str(path))
    assert result.exit_code == 2, result.output
    assert "container.references.1:" in result.output
    assert "container.image" not in result.output


def test_missing_role_is_reported_before_unknown_tag(
    tmp_path, project, launcher, without_tag
):
    without_tag()
    path = _profile(tmp_path, project)
    text, removed = re.subn(
        r"\[review\]\n.*?(?=\[finalization\])", "", path.read_text(),
        flags=re.DOTALL,
    )
    assert removed == 1
    path.write_text(text)
    result = invoke(tmp_path, "start", "x-1", "--profile", str(path))
    assert result.exit_code == 2, result.output
    assert "review: required" in result.output
    assert "container.image" not in result.output


@pytest.mark.parametrize("error", [
    ValueError(TAG_PROBLEM),
    PermissionError(13, "Permission denied", "/paket/agent-image"),
])
def test_unknown_tag_keeps_cause(monkeypatch, error):
    def fail():
        raise error

    monkeypatch.setattr(runner_container, "image_tag", fail)
    with pytest.raises(ValueError) as caught:
        runner_container.agent_image({}, {})
    assert str(caught.value) == (
        f"container.image: Image-Tag nicht bestimmbar: {error}; "
        "[container] image im Profil oder KI_DEV_AGENT_IMAGE setzen"
    )


def test_unexpected_tag_error_is_not_translated(monkeypatch):
    def fail():
        raise RuntimeError("Programmfehler")

    monkeypatch.setattr(runner_container, "image_tag", fail)
    with pytest.raises(RuntimeError, match="Programmfehler"):
        runner_container.agent_image({}, {})


@pytest.mark.usefixtures("image_present")
@pytest.mark.parametrize(("image", "variable", "expected"), [
    ("x:1", None, "x:1"),
    (None, "var:1", "var:1"),
])
def test_given_image_starts_without_known_tag(
    tmp_path, project, monkeypatch, launched, without_tag,
    image, variable, expected,
):
    writing_mock(monkeypatch)
    without_tag()
    if variable is not None:
        monkeypatch.setenv(VARIABLE, variable)
    start(tmp_path, _profile(tmp_path, project, image))
    assert _task(tmp_path)["agent_image"] == expected
    assert set(launched) == {expected}
