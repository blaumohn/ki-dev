"""Ablauf und Nachprüfung des Rundungsbeispiels."""

import sys
from pathlib import Path

from plumbum import local

from ki_dev.flow.model import load_flow_file
from ki_dev.flow.templates import text
from ki_dev.runner.turns import declared_turns

REPO = Path(__file__).resolve().parents[1]
PACKAGE = REPO / "workflows" / "implement_recheck"
EXAMPLE = REPO / "examples" / "rounding"


def test_package_loads_with_recheck_before_freeze():
    flow = load_flow_file(PACKAGE / "implement_recheck.toml")
    assert flow.name == "implement_recheck"
    assert flow.bindings["recheck"].do == "checks.recheck"
    targets = {
        (edge.source, edge.event): edge.target
        for edge in flow.transitions
    }
    passed, deferred = flow.candidates("implement.review", "PASS")
    assert passed.cond == ("full_checks",)
    assert passed.target == "implement.recheck"
    # Zurückgestellte Prüfungen: Schlussvorlauf, dann erst nachrechnen.
    assert deferred.target == "implement.final_checks"
    assert targets[("implement.final_checks", "checks_passed")] == (
        "implement.recheck"
    )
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


def recheck(version, tmp_path):
    (tmp_path / "rounding.py").write_bytes(
        (EXAMPLE / "versions" / version).read_bytes()
    )
    script = (EXAMPLE / "recheck_cases.py").read_text(encoding="utf-8")
    return (local[sys.executable]["-"] << script).run(
        cwd=tmp_path, retcode=None, timeout=10,
    )


def test_recheck_accepts_solution_and_names_wrong_cases(tmp_path):
    assert recheck("half_up.py", tmp_path) == (0, "", "")
    code, stdout, stderr = recheck("memorized.py", tmp_path)
    assert code == 1
    assert stderr == ""
    assert stdout.splitlines() == [
        "0 → 100, erwartet 0",
        "49 → 100, erwartet 0",
        "350 → 300, erwartet 400",
        "1049 → 300, erwartet 1000",
        "1051 → 300, erwartet 1100",
    ]
