"""Der entfernte Befehl fehlt im CLI und in den Importen."""

import ast
import re
from importlib.util import resolve_name
from pathlib import Path

import pytest

from ki_dev.cli import main

SOURCE = Path(__file__).resolve().parents[1] / "src" / "ki_dev"
REMOVED = {
    f"ki_dev.step.{name}" for name in (
        "cli", "forms", "help", "local", "map", "source", "beads_source"
    )
}


@pytest.mark.parametrize(
    "args", [["--help"], ["-f", "implement", "--help"]]
)
def test_help_does_not_list_step(tmp_path, monkeypatch, capsys, args):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("KI_DEV_FLOW_PATH", raising=False)
    with pytest.raises(SystemExit) as caught:
        main(args)
    assert caught.value.code == 0
    assert not re.search(r"\bstep\b", capsys.readouterr().out)


@pytest.mark.parametrize(
    "args", [["step"], ["-f", "implement", "step", "X", "Y"]]
)
def test_removed_command_fails_without_traceback(
    tmp_path, monkeypatch, capsys, args,
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("KI_DEV_FLOW_PATH", raising=False)
    with pytest.raises(SystemExit) as caught:
        main(args)
    assert caught.value.code != 0
    out, err = capsys.readouterr()
    assert "Traceback" not in out + err


def test_removed_modules_are_absent_and_have_no_importers():
    for module in REMOVED:
        assert not (
            SOURCE / "step" / f"{module.split('.')[-1]}.py"
        ).exists()
    for path in SOURCE.parent.rglob("*.py"):
        package = ".".join(path.parent.relative_to(SOURCE.parent).parts)
        tree = ast.parse(path.read_bytes(), filename=str(path))
        for node in ast.walk(tree):
            imports = _import_names(node, package)
            assert not REMOVED.intersection(imports), (
                path,
                node.lineno,
            )


def _import_names(node: ast.AST, package: str) -> set[str]:
    if isinstance(node, ast.Import):
        return {alias.name for alias in node.names}
    if isinstance(node, ast.ImportFrom):
        module = resolve_name(
            "." * node.level + (node.module or ""), package
        )
        return {
            module,
            *(f"{module}.{alias.name}" for alias in node.names),
        }
    return set()
