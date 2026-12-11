"""Eingaben der deklarierten Übergabe."""

import pytest

from ki_dev.flow.model import load_flow
from ki_dev.handoff.rendering import InputMissingError, missing_input
from ki_dev.handoff.turn import hand_over
from ki_dev.ops.checks.preflight import (
    PreflightConfigError,
    load_preflight_config,
)
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.context.blocks import state_turn
from ki_dev.ops.context.guidelines import GuidelineSection
from ki_dev.ops.context.turn_input import MissingTurnData, TurnInput
from tests.handoff_fixtures import _preflight_project
from tests.handoff_fixtures import bd as bd
from tests.source_helpers import TRANSCRIPTS, verbatim_sources
from tests.turn_helpers import handoff_of


def test_missing_input_reports_origin_and_accepts_present_value():
    inputs = [("facts", "review")]
    missing_input("Übergabe", inputs, {"facts": None})

    with pytest.raises(InputMissingError) as error:
        missing_input("Übergabe", inputs, {})

    assert str(error.value) == (
        "Übergabe braucht facts "
        "(aus review)"
    )


def test_optional_input_may_be_absent_but_required_object_may_not():
    optional = [("feedback", {"from": "write", "optional": True})]
    required = [("feedback", {"from": "write", "optional": False})]
    missing_input("Übergabe", optional, {})
    with pytest.raises(InputMissingError, match="aus write"):
        missing_input("Übergabe", required, {})


def test_implement_handoff_lists_project_checks(bd, tmp_path):
    _preflight_project(
        tmp_path,
        checks='[{name="syntax", argv=["sh", "-n", "a b.sh"], '
        'timeout_s=20}]',
    )

    result = handoff_of("implement")

    assert result.exit_code == 0, result.text
    assert (
        "`[tool.ki-dev.handoff.preflight.checks]` in `pyproject.toml`"
        in result.text
    )
    assert (
        "- syntax: sh -n 'a b.sh' [round (je Runde), Zeitgrenze 20.0 s]"
        in result.text
    )


@pytest.mark.parametrize(
    "project_text",
    [None, "[tool.other]\nx = 1\n",
     "[tool.ki-dev.handoff.preflight]\nchecks = 7\n",
     "[tool.ki-dev.handoff.preflight]\nchecks = []\n"],
)
def test_implement_handoff_reports_preflight_config_error(
    bd, tmp_path, project_text,
):
    config = tmp_path / "pyproject.toml"
    if project_text is not None:
        config.write_text(project_text)

    with pytest.raises(PreflightConfigError) as preflight:
        load_preflight_config(tmp_path)
    with pytest.raises(PreflightConfigError) as handoff:
        handoff_of("implement")

    assert str(handoff.value) == str(preflight.value)


def test_implement_template_rejects_missing_check_data():
    flow = load_flow("implement")
    subject = TurnInput(
        BeadInput(id="x-1"), flow, "implement", relay=True,
        subagents_locked=False,
        guidelines=(GuidelineSection("q.yaml", "regel", "Regel"),),
    )

    with pytest.raises(
        MissingTurnData, match="Übergabe braucht checks",
    ):
        hand_over(flow, state_turn(flow, "implement"), subject)



def _review_rendering(*issues, criteria_checks=None):
    from ki_dev.handoff.package import load_package_ops
    from ki_dev.handoff.rendering import Rendering
    from ki_dev.ops.context.checks import CheckList

    flow = load_flow("materialize")
    reads = iter(issues)
    section = GuidelineSection("q.yaml", "regel", "Regel")
    return Rendering(
        lambda: next(reads), flow, load_package_ops(flow),
        lambda _turn, _issue: (section,),
        criteria_checks=criteria_checks,
        checks=CheckList("Profil", ()),
        resolve_sources=verbatim_sources,
    )


def _stand(title, criteria):
    return BeadInput(
        id="x-1", title=title, description="D", design="E",
        acceptance_criteria=criteria, source_refs=["a.md#L1-L2"],
        model_tier="mittel",
    )


UNCOVERED = "1. [error] `python -m pytest tests/x.py`"


def test_rendering_rereads_issue_but_vets_criteria_once():
    from ki_dev.ops.context.bead_input import BeadInputInvalidError

    with pytest.raises(BeadInputInvalidError, match="ohne \\[\\[tests"):
        _review_rendering(
            _stand("Stand", UNCOVERED), criteria_checks=()
        ).text(
            "materialize.review", {}, [], guards=frozenset(),
            relay=True, subagents_locked=False, transcripts=TRANSCRIPTS,
        )

    rendering = _review_rendering(
        _stand("Erster Stand", "1. [error] Fehler gemeldet"),
        _stand("Zweiter Stand", UNCOVERED),
        criteria_checks=(),
    )
    review = "materialize.review"
    no = frozenset()
    first = rendering.text(review, {}, [], guards=no, relay=True,
    subagents_locked=False,
    transcripts=TRANSCRIPTS)
    second = rendering.text(review, {}, [], guards=no, relay=True,
    subagents_locked=False,
    transcripts=TRANSCRIPTS)
    assert "Erster Stand" in first
    assert "Zweiter Stand" in second


def test_none_counts_as_missing_only_for_a_role_answer():
    inputs = [("feedback", "write"), ("facts", "preflight")]
    data = {"feedback": None, "facts": None}
    with pytest.raises(InputMissingError, match="feedback"):
        missing_input("Übergabe", inputs, data, lambda s: s == "write")
    missing_input("Übergabe", inputs[1:], data, lambda s: s == "write")
