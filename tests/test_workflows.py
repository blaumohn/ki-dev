"""Beispielpakete unter ``workflows/`` (ki-dev-ablauf-sd2d.20.1)."""

import shutil
from pathlib import Path

import pytest
from plumbum import local

from ki_dev.cli import main

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ("implement_recheck", "kurz", "schichten", "umgebung")
# Zusammengesetzt, damit diese Datei selbst keine Fundstelle ist.
OLD_LOCATIONS = ("/".join(("examples", "pakete")),
                 "/".join(("tests", "flow_packages")))
RECORDINGS = ":(exclude,glob)docs/beispiele/*/laeufe/*/lauf.txt"


def old_location_mentions(repo: Path) -> list[str]:
    patterns = [arg for old in OLD_LOCATIONS for arg in ("-e", old)]
    _, stdout, _ = local["git"].run(
        ["-C", str(repo), "grep", "-l", "-F", *patterns, "--", ".",
         RECORDINGS],
        retcode=(0, 1), timeout=30,
    )
    return stdout.splitlines()


def test_no_file_names_an_old_package_location():
    assert old_location_mentions(ROOT) == []


@pytest.mark.parametrize("old", OLD_LOCATIONS)
def test_old_package_location_is_reported(tmp_path, old):
    recording = tmp_path / "docs/beispiele/x/laeufe/x-1/lauf.txt"
    recording.parent.mkdir(parents=True)
    recording.write_text(old, encoding="utf-8")
    doc = tmp_path / "doc.md"
    doc.write_text(f"Paket {old}/x\n", encoding="utf-8")
    git = local["git"]["-C", str(tmp_path)]
    git("init", "-q")
    git("add", ".")

    assert old_location_mentions(tmp_path) == ["doc.md"]


def test_workflows_hold_exactly_the_example_packages():
    entries = (ROOT / "workflows").iterdir()
    folders = [path.name for path in entries if path.is_dir()]
    assert sorted(folders) == list(PACKAGES)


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


@pytest.mark.parametrize("readme", ["README.md", "README.en.md"])
def test_root_readme_links_workflows_readme(readme):
    text = (ROOT / readme).read_text(encoding="utf-8")
    assert f"](workflows/{readme})" in text
