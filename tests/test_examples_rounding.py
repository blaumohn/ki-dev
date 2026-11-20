"""Beispielpaket rounding: lädt, bleibt klein und hat jede Vorlage."""

import ast
from pathlib import Path
from types import SimpleNamespace

from ki_dev.flow.model import load_flow_file
from ki_dev.flow.templates import text
from ki_dev.runner.turns import declared_turns

PACKAGE = Path(__file__).resolve().parents[1] / "examples" / "pakete"
MODULE = PACKAGE / "rounding" / "__init__.py"
VERSIONS = PACKAGE.parent / "rounding" / "versions"


def test_package_loads_with_recheck_before_freeze():
    flow = load_flow_file(PACKAGE / "rounding.toml")
    assert flow.bindings["recheck"].do == "recheck"
    targets = {
        (edge.source, edge.event): edge.target
        for edge in flow.transitions
    }
    assert targets[("implement.review", "PASS")] == "implement.recheck"
    assert targets[("implement.recheck", "ok")] == "implement.freeze"
    assert {
        edge.source for edge in flow.transitions
        if edge.target == "implement.freeze"
    } <= {"implement.recheck", "implement.freeze"}
    assert [
        edge.target for edge in flow.transitions
        if edge.source == "implement.rebase_checks"
        and edge.cond == ("full_checks",)
    ] == ["implement.recheck"]
    for turn in declared_turns(flow):
        assert text(flow.templates, turn.template, flow.root).strip()


def test_module_is_short_and_recheck_has_at_most_ten_lines():
    source = MODULE.read_text(encoding="utf-8")
    assert len(source.splitlines()) <= 15
    assert "package_ops" not in source
    recheck = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "recheck"
    )
    assert recheck.end_lineno - recheck.lineno + 1 <= 10


def recheck(version, tmp_path):
    namespace = {}
    code = compile(MODULE.read_text("utf-8"), str(MODULE), "exec")
    exec(code, namespace)
    (tmp_path / "rounding.py").write_bytes(
        (VERSIONS / version).read_bytes()
    )
    return namespace["recheck"](SimpleNamespace(workdir=tmp_path))


def test_recheck_accepts_solution_and_names_wrong_cases(tmp_path):
    solution = recheck("half_up.py", tmp_path)
    assert solution == {"event": "ok", "wrong": []}
    result = recheck("memorized.py", tmp_path)
    assert result["event"] == "wrong"
    assert "0 → 100, erwartet 0" in result["wrong"]
