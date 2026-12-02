"""Eigene Vorlagen und Prüffragen des Beispielpakets schichten."""

import json
from pathlib import Path

import pytest

from ki_dev.cli import main
from ki_dev.flow.model import load_flow_file
from ki_dev.flow.templates import text
from ki_dev.flow_ops.review import baseline
from ki_dev.handoff import projection
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.review_decision import (
    DEFAULT_REVIEW_DETAIL_MAX_CHARS as LIMIT,
)
from ki_dev.review_decision import (
    ReviewContractError,
    parse_verdict,
)
from ki_dev.runner.turns import declared_turns
from tests.turn_helpers import project_turn

REPO = Path(__file__).resolve().parents[1]
PACKAGE = REPO / "workflows" / "schichten"


@pytest.fixture
def package(monkeypatch, tmp_path):
    monkeypatch.chdir(REPO)
    monkeypatch.setenv("KI_DEV_FLOW_PATH", "workflows/schichten")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setattr(
        baseline, "resolve_run_base", lambda *_: "test-git-base",
    )
    issue = BeadInput(
        id="x-1", title="Beispiel", description="Slug erzeugen",
        design="Regeln einzeln anwenden",
        acceptance_criteria=(
            "1. Slug erzeugen\n2. [error] Typfehler melden"
        ),
    )
    monkeypatch.setattr(projection, "read_issue", lambda *_: issue)
    return tmp_path


def invoke(capsys, *args, code=0):
    with pytest.raises(SystemExit) as raised:
        main(["-f", "schichten", *args])
    out, err = capsys.readouterr()
    assert raised.value.code == code, (out, err)
    return out, err


def test_projection_uses_package_implementer_template(package):
    out = project_turn("schichten", "implement").text
    assert out.startswith("Schritt: implement\nBead: x-1")
    assert "Rolle: Umsetzer." in out
    assert "ki-dev -f schichten resume RUN --answer" in out
    assert text("schichten", "role-implement", PACKAGE).split(
        "Rolle: Umsetzer."
    )[1].split("${answer_done}")[0] in out


def test_review_handoff_contains_rule_by_rule(package):
    preflight = json.dumps({
        "event": "checks_passed", "facts": ["full_checks"],
        "report": None, "finding": None,
    })
    out = project_turn(
        "schichten",
        "implement.review",
        (("implement.preflight", preflight),),
    ).text
    flow = load_flow_file(PACKAGE / "schichten.toml")
    assert flow.review_questions["rule_by_rule"] in out
    assert '"rule_by_rule"' in out
    assert "requirement_ref = Nummer" in out
    assert "event decision" in out
    assert "alle Kriterien erfüllt" in out


def test_start_without_package_path_is_rejected(monkeypatch, capsys):
    monkeypatch.delenv("KI_DEV_FLOW_PATH", raising=False)
    out, err = invoke(capsys, "start", "x-1", code=2)
    assert not out
    assert "Ablauf schichten nicht gefunden" in err


def test_missing_rule_by_rule_is_a_contract_error(package):
    flow = load_flow_file(PACKAGE / "schichten.toml")
    assert set(flow.review_questions) == {"rule_by_rule"}
    answer = {
        "event": "PASS", "detail": "", "requirement_ref": None,
        "answers": {}, "observations": [],
    }
    with pytest.raises(
        ReviewContractError, match=r"answers\.rule_by_rule",
    ):
        parse_verdict(
            answer, flow, detail_limit=LIMIT, state="implement.review"
        )
    answer["answers"] = {"rule_by_rule": "1. erfüllt\n2. erfüllt"}
    verdict = parse_verdict(
            answer, flow, detail_limit=LIMIT, state="implement.review"
        )
    assert verdict.event == "PASS"


def test_package_is_data_and_has_every_declared_template(package):
    flow_text = (PACKAGE / "schichten.toml").read_text(encoding="utf-8")
    assert 'ops = "ki_dev.runner.cli"' in flow_text
    assert not list((PACKAGE / "templates" / "schichten").rglob("*.py"))
    flow = load_flow_file(PACKAGE / "schichten.toml")
    for turn in declared_turns(flow):
        assert text(flow.templates, turn.template, flow.root).strip()
