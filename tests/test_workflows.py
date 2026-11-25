"""Beispielpakete unter ``workflows/`` (ki-dev-ablauf-sd2d.20.1)."""

import shutil
from pathlib import Path

import pytest

from ki_dev.cli import main

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ("implement_recheck", "kurz", "schichten", "umgebung")


@pytest.mark.parametrize("name", PACKAGES)
def test_package_loads_alone_by_name(
    name, tmp_path, monkeypatch, capsys,
):
    # Die Kopie belegt, dass der Ordner in sich vollständig ist.
    package = tmp_path / name
    shutil.copytree(ROOT / "workflows" / name, package)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("KI_DEV_FLOW_PATH", str(package))

    with pytest.raises(SystemExit) as raised:
        main(["-f", name, "--help"])

    out, err = capsys.readouterr()
    assert raised.value.code == 0, err
    assert str(package / f"{name}.toml") in err
    assert "start" in out


@pytest.mark.parametrize("name", PACKAGES)
def test_package_loads_from_relative_search_path(
    name, monkeypatch, capsys,
):
    monkeypatch.chdir(ROOT)
    monkeypatch.setenv("KI_DEV_FLOW_PATH", f"workflows/{name}")

    with pytest.raises(SystemExit) as raised:
        main(["-f", name, "--help"])

    out, err = capsys.readouterr()
    assert raised.value.code == 0, err
    assert f"workflows/{name}/{name}.toml" in err
    assert "start" in out
