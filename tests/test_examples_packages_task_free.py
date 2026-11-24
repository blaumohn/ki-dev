"""Beispielpakete enthalten keine Bezeichner ihrer Aufgaben."""

import shutil
from pathlib import Path

import pytest

from ki_dev.flow.model import load_flow_file

WORKFLOWS = Path(__file__).resolve().parents[1] / "workflows"
# Fachbegriffe aus den Beispiel-Repos und ihre Namensbestandteile.
TASK_NAMES = {
    "implement_recheck": ("round", "euro", "cent"),
    "schichten": ("slug",),
}


@pytest.mark.parametrize(
    "package",
    [WORKFLOWS / name / f"{name}.toml" for name in TASK_NAMES],
    ids=lambda path: path.stem,
)
def test_package_omits_task_names(package, monkeypatch):
    assert_task_free(package, monkeypatch)


def assert_task_free(package, monkeypatch):
    for path in package_files(package, monkeypatch):
        relative = str(path.relative_to(package.parent))
        contents = path.read_text(encoding="utf-8").casefold()
        for name in TASK_NAMES[package.stem]:
            assert name not in relative.casefold(), relative
            assert name not in contents, relative


def package_files(package, monkeypatch):
    root = package.parent
    paths = set()
    open_path = Path.open

    def record_open(path, *args, **kwargs):
        stream = open_path(path, *args, **kwargs)
        if path.is_relative_to(root):
            paths.add(path)
        return stream

    with monkeypatch.context() as loader:
        loader.setattr(Path, "open", record_open)
        flow = load_flow_file(package)

    # Auch Vorlagen aus dem Cache und lokale Python-Quellen prüfen.
    paths.update((root / "templates" / flow.templates).rglob("*.txt"))
    for ops in (flow.ops, flow.pattern_ops):
        if ops is not None and ops.startswith("./"):
            head, *submodules = ops.removeprefix("./").split("/")
            module = root / head
            if submodules or module.is_dir():
                paths.update(module.rglob("*.py"))
            else:
                paths.add(module.with_suffix(".py"))
    return sorted(paths)


@pytest.mark.parametrize(("ops", "source"), [
    ("./helper", "helper.py"),
    ("./helper/checks", "helper/checks.py"),
    ("./helper", "helper/__init__.py"),
])
def test_task_names_in_local_ops_are_detected(
    tmp_path, ops, source, monkeypatch,
):
    original = WORKFLOWS / "implement_recheck/implement_recheck.toml"
    package = tmp_path / original.name
    shutil.copytree(
        original.parent / "templates", tmp_path / "templates",
    )
    package.write_text(original.read_text(encoding="utf-8").replace(
        'ops = "ki_dev.runner.cli"', f'ops = "{ops}"',
    ), encoding="utf-8")
    module = tmp_path / source
    module.parent.mkdir(exist_ok=True)
    if module.parent != tmp_path:
        (module.parent / "__init__.py").touch()
    module.write_text("round_to_euro = None\n", encoding="utf-8")

    with pytest.raises(AssertionError, match=source):
        assert_task_free(package, monkeypatch)


def test_task_names_in_local_catalog_are_detected(
    tmp_path, monkeypatch,
):
    original = WORKFLOWS / "implement_recheck/implement_recheck.toml"
    package = tmp_path / original.name
    shutil.copytree(
        original.parent / "templates", tmp_path / "templates",
    )
    source = original.read_text(encoding="utf-8")
    pattern_start = source.index("[pattern.")
    pattern_end = source.index("[op.recheck]")
    catalog = tmp_path / "patterns" / "custom.toml"
    catalog.parent.mkdir()
    catalog.write_text(
        source[pattern_start:pattern_end].replace(
            "Nachrechnen fand falsche Ergebnisse",
            "round_to_euro lieferte falsche Ergebnisse",
        ),
        encoding="utf-8",
    )
    package.write_text(
        (source[:pattern_start] + source[pattern_end:]).replace(
            '"ki_dev:finalize"]',
            '"ki_dev:finalize", "./patterns/custom"]',
        ),
        encoding="utf-8",
    )

    with pytest.raises(AssertionError, match=r"patterns/custom\.toml"):
        assert_task_free(package, monkeypatch)
