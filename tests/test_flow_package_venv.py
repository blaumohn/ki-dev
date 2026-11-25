"""Paket mit eigener Umgebung (ki-dev-ablauf-krn3): die Op des Pakets
``workflows/umgebung`` startet ``tool.py`` im Interpreter des
Paket-``.venv``; der Exitstatus ergibt das Ereignis. Das Modul ist
zugleich das Beispiel der Doku."""

import shutil
import sys
from pathlib import Path

import pytest

from ki_dev.flow.model import load_flow_file
from ki_dev.flow.package import import_ops
from ki_dev.handoff.package_functions import Context

ROOT = Path(__file__).parents[1]
PACKAGE = ROOT / "workflows" / "umgebung"
SECTIONS = {
    "de": ("## Operation mit eigener Umgebung",
           "## Prüfbefehl mit `checks.recheck`"),
    "en": ("## Operation with its own environment",
           "## Running a check with `checks.recheck`"),
}


def section(language):
    doc = (ROOT / "docs" / f"ablaufpakete.{language}.md").read_text(
        encoding="utf-8"
    )
    heading, following = SECTIONS[language]
    rest = doc.split(f"\n{heading}\n", 1)[1]
    body, after = rest.split("\n## ", 1)
    assert f"## {after}".startswith(following)
    return body


@pytest.mark.parametrize("language", ["de", "en"])
def test_documented_op_is_the_package_module(language):
    source = (PACKAGE / "umgebung.py").read_text(encoding="utf-8")
    body = section(language)
    assert f"```python\n{source}```" in body
    assert "```sh" not in body


@pytest.fixture
def package(tmp_path):
    copy = tmp_path / "umgebung"
    shutil.copytree(PACKAGE, copy)
    return copy


@pytest.fixture
def package_venv(package):
    bin_dir = package / ".venv" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "python").symlink_to(sys.executable)
    return package


@pytest.fixture
def workdir(tmp_path):
    path = tmp_path / "work"
    path.mkdir()
    return path


def run_tool(package):
    ops = import_ops(load_flow_file(package / "umgebung.toml"))
    return ops.run_tool


def test_op_writes_output_in_workdir(package_venv, workdir):
    (workdir / "input.txt").write_text("eins zwei\ndrei\n", "utf-8")

    event = run_tool(package_venv)(Context(workdir, {}))

    assert event == "produced"
    assert (workdir / "output.txt").read_text(encoding="utf-8") == "3\n"


def test_failing_tool_is_the_failed_event(package_venv, workdir):
    event = run_tool(package_venv)(Context(workdir, {}))

    assert event == "failed"
    assert not (workdir / "output.txt").exists()


def test_missing_package_venv_is_an_error(package, workdir):
    (workdir / "input.txt").write_text("eins\n", "utf-8")

    with pytest.raises(OSError):
        run_tool(package)(Context(workdir, {}))

    assert not (workdir / "output.txt").exists()
