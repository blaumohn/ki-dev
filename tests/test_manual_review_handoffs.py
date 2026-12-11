"""Projektion des Review-Musters mit Antworten je Zustand."""

from __future__ import annotations

import json

import pytest

from ki_dev.handoff.package import AnswerError
from ki_dev.handoff.rendering import InputMissingError
from tests.fake_bd_command import BdScript
from tests.guideline_fixtures import write_guidelines
from tests.handoff_fixtures import (
    FULL,
    _command,
    _preflight_project,
    write_smoke_preflight,
)
from tests.turn_helpers import project_turn

REVIEW_FINDINGS = {
    "answers": dict.fromkeys(
        ("invalid_input", "fake_only", "out_of_scope"),
        "nichts gefunden",
    ),
    "observations": [],
}

PREFLIGHT = {
    "event": "checks_passed",
    "facts": ["full_checks"],
    "report": None,
    "finding": None,
}


@pytest.fixture
def project(monkeypatch, tmp_path, tmp_path_factory):
    BdScript(
        tmp_path_factory.mktemp("bd"), stdout=json.dumps([FULL])
    ).install(monkeypatch)
    write_guidelines(tmp_path)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _verdict(event: str, ref: str | None = None, **extra) -> dict:
    return {
        "event": event,
        "detail": "Befund",
        "requirement_ref": ref,
        **extra,
    }


# --- map: fix → correction, PASS ------------------------------------


def test_map_review_fix_hands_the_finding_to_the_writer(project):
    review = json.dumps(_verdict("fix", "AC1"))
    result = project_turn(
        "map", "map.review", (("map.review", review),)
    )
    assert result.exit_code == 0, result.text
    assert result.text.startswith("Empfänger: Umsetzer")
    assert "Review-Befund (fix, CHANGES, AC1): Befund" in result.text
    assert "- fix → map.correction" in result.text


def test_map_review_pass_ends_with_the_next_flow(project):
    review = json.dumps(_verdict("PASS"))
    result = project_turn(
        "map", "map.review", (("map.review", review),)
    )
    assert result.exit_code == 0, result.text
    assert "Review-Urteil PASS (PASS)" in result.text
    assert "`ki-dev -f graph start x-1`" in result.text


def test_same_answer_gives_same_output_and_stores_nothing(project):
    review = json.dumps(_verdict("fix", "AC1"))
    before = sorted(p.name for p in project.iterdir())
    args = ("map", "map.review", (("map.review", review),))
    assert project_turn(*args).text == project_turn(*args).text
    assert sorted(p.name for p in project.iterdir()) == before


def test_correction_needs_the_verdict_from_the_review(project):
    with pytest.raises(InputMissingError) as caught:
        project_turn("map", "map.correction")
    assert "map.correction braucht verdict (aus map.review" in str(
        caught.value
    )
    review = json.dumps(_verdict("fix", "AC1"))
    supplied = project_turn(
        "map", "map.correction", (("map.review", review),)
    )
    assert supplied.exit_code == 0, supplied.text
    assert "Review-Befund (fix" in supplied.text


def test_correction_done_sends_the_follow_up_with_feedback(project):
    done = json.dumps({"feedback": "Abschnitt ergänzt"})
    result = project_turn(
        "map", "map.correction", (("map.correction", done),)
    )
    assert result.exit_code == 0, result.text
    assert "Erneute Prüfung nach Korrekturen" in result.text
    assert "| Abschnitt ergänzt" in result.text


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        ("kein json", "kein JSON"),
        ({"feedback": " "}, "feedback: pattern"),
        ({"feedback": "x" * 601}, "feedback: maxLength"),
        ({"anders": 1}, "additionalProperties"),
    ],
)
def test_invalid_done_answer_is_rejected(project, answer, message):
    done = answer if isinstance(answer, str) else json.dumps(answer)
    with pytest.raises(AnswerError) as caught:
        project_turn(
            "map", "map.correction", (("map.correction", done),)
        )
    assert message in str(caught.value)
    assert "xxx" not in str(caught.value)


def test_invalid_review_answer_hides_raw_value(project):
    review = json.dumps({"event": "GEHEIM", "detail": ""})
    with pytest.raises(
        AnswerError, match=r"Review-Antwort ungültig"
    ) as caught:
        project_turn("map", "map.review", (("map.review", review),))
    assert "GEHEIM" not in str(caught.value)


def test_human_decision_takes_its_edge(project):
    entscheidung = json.dumps(
        {"event": "correct", "decision_text": "Weiter mit Variante B"}
    )
    review = json.dumps(_verdict("decision"))
    result = project_turn(
        "map",
        "map.decision",
        (
            ("map.decision", entscheidung),
            ("map.review", review),
        ),
    )
    assert result.exit_code == 0, result.text
    assert result.text.startswith("Empfänger: Umsetzer")
    with pytest.raises(
        AnswerError, match="Antwort in map.decision ungültig"
    ):
        project_turn(
            "map",
            "map.decision",
            (("map.decision", '{"event": "PASS"}'),),
        )


# --- implement: Vorlauf, Wächter, Eingaben -------------------


def test_pass_needs_the_preflight_facts_as_input(project):
    review = json.dumps(_verdict("PASS", **REVIEW_FINDINGS))
    with pytest.raises(
        InputMissingError,
        match=(
            r"implement\.review --PASS--> braucht facts "
            r"\(aus implement\.preflight"
        ),
    ):
        project_turn(
            "implement",
            "implement.review",
            (("implement.review", review),),
        )


def test_pass_with_preflight_answer_finishes(project):
    review = json.dumps(_verdict("PASS", **REVIEW_FINDINGS))
    vorlauf = json.dumps(PREFLIGHT)
    result = project_turn(
        "implement",
        "implement.review",
        (
            ("implement.review", review),
            ("implement.preflight", vorlauf),
        ),
    )
    assert result.exit_code == 0, result.text
    assert "Review-Urteil PASS" in result.text
    assert not (project / ".local").exists()


def test_pass_after_partial_run_is_refused_by_the_guard(project):
    review = json.dumps(_verdict("PASS", **REVIEW_FINDINGS))
    vorlauf = json.dumps(PREFLIGHT | {"facts": []})
    with pytest.raises(
        AnswerError,
        match=r"Ereignis PASS nicht erlaubt \(Wächter full_checks\)",
    ):
        project_turn(
            "implement",
            "implement.review",
            (
                ("implement.review", review),
                ("implement.preflight", vorlauf),
            ),
        )


def test_invalid_preflight_answer_is_rejected(project):
    review = json.dumps(_verdict("PASS"))
    vorlauf = json.dumps({"event": "checks_passed"})
    with pytest.raises(
        AnswerError, match="Antwort von implement.preflight ungültig"
    ):
        project_turn(
            "implement",
            "implement.review",
            (
                ("implement.review", review),
                ("implement.preflight", vorlauf),
            ),
        )


def test_review_handoff_needs_the_preflight_data(project):
    with pytest.raises(
        InputMissingError,
        match=r"braucht facts \(aus implement\.preflight",
    ):
        project_turn("implement", "implement.review")


def test_written_answer_runs_the_preflight_into_the_review(
    project, capsys
):
    _preflight_project(
        project, checks=f"[{_command('tests', 'print(1)')}]"
    )
    result = project_turn(
        "implement", "implement", (("implement", "{}"),)
    )
    assert result.exit_code == 0, result.text
    assert result.text.startswith("Schritt: review\n")
    assert "- tests: PASS" in result.text
    assert "Vorlauf: tests läuft" in capsys.readouterr().err


def test_review_control_becomes_options_for_the_next_call(project):
    review = json.dumps(_verdict(
        "fix", "AC1", preflight_skip={"tests": "nur Doku"},
        **REVIEW_FINDINGS,
    ))
    (project / "pyproject.toml").write_text(
        "[tool.ki-dev.handoff.preflight]\n"
        "corrections = []\n"
        f"checks = [{_command('tests', 'print(1)')}]\n"
    )
    result = project_turn(
        "implement", "implement.review", (("implement.review", review),)
    )
    assert result.exit_code == 0, result.text
    assert "an `resume` mit Vorlauf anhängen" in result.text
    assert "--preflight-skip 'tests=nur Doku'" in result.text


# --- Antwortformat in Schreib- und Korrekturübergaben ---------------

DONE_FORMAT = 'genau ein JSON-Objekt: {} oder {"feedback": "…"}'


def test_write_handoff_names_the_done_format(project):
    write_smoke_preflight(project)
    result = project_turn('implement', 'implement')
    assert result.exit_code == 0, result.text
    assert DONE_FORMAT in result.text


def test_correction_handoff_names_the_done_format(project):
    review = json.dumps(_verdict("fix", "AC1", **REVIEW_FINDINGS))
    vorlauf = json.dumps(PREFLIGHT)
    result = project_turn(
        "implement",
        "implement.review",
        (
            ("implement.review", review),
            ("implement.preflight", vorlauf),
        ),
    )
    assert result.exit_code == 0, result.text
    assert result.text.startswith("Empfänger: Umsetzer")
    assert DONE_FORMAT in result.text


def test_review_handoff_keeps_its_verdict_format(project):
    vorlauf = json.dumps(PREFLIGHT)
    result = project_turn(
        "implement",
        "implement.review",
        (("implement.preflight", vorlauf),),
    )
    assert result.exit_code == 0, result.text
    assert DONE_FORMAT not in result.text


def test_manual_fix_at_round_limit_halts_without_handoff(
    project, monkeypatch
):
    from ki_dev.flow_ops.review.model import ReviewModel

    original = ReviewModel.__init__

    def at_limit(model, pending=None, data=None, limits=None):
        original(model, pending, data, limits)
        model.data["rounds"] = 5
        if "flow" in model.limits:
            model.limits["flow"]["max_failed_corrections"] = 10

    monkeypatch.setattr(ReviewModel, "__init__", at_limit)
    review = json.dumps(_verdict("fix", "AC1"))
    result = project_turn(
        "map", "map.review", (("map.review", review),)
    )
    assert result.exit_code == 1, result.text
    assert result.text == (
        "Halt: escalation.changes_rounds_exhausted\n"
    )
    assert "Empfänger" not in result.text
    assert not (project / ".local").exists()


@pytest.mark.parametrize(
    ("refs", "rounds", "ref", "cause"),
    [
        (["AC1", "AC1"], 2, "AC1", "stagnation"),
        (["AC2", "AC2"], 2, "AC1", None),
        (["AC1", "AC1"], 2, "AC1", "changes_refused"),
    ],
)
def test_projection_uses_same_review_guards(
    project, monkeypatch, refs, rounds, ref, cause
):
    from ki_dev.flow_ops.review.model import ReviewModel

    original = ReviewModel.__init__

    def seeded(model, pending=None, data=None, limits=None):
        original(model, pending, data, limits)
        model.data.update(
            rounds=rounds, failed_corrections=rounds, fix_refs=refs
        )
        if "flow" in model.limits:
            model.limits["flow"].update(
                changes_rounds=(
                    2 if cause == "changes_refused" else 5
                ),
                max_failed_corrections=(
                    2 if cause == "changes_refused" else 10
                ),
            )

    monkeypatch.setattr(ReviewModel, "__init__", seeded)
    review = json.dumps(_verdict("fix", ref))
    result = project_turn(
        "map", "map.review", (("map.review", review),)
    )
    if cause:
        assert result.exit_code == 1, result.text
        assert result.text.startswith(f"Halt: escalation.{cause}\n")
        assert "Ursache/Lösungsansatz" in result.text
        assert "Empfänger" not in result.text
    else:
        assert result.exit_code == 0, result.text
        assert result.text.startswith("Empfänger: Umsetzer")
    assert not (project / ".local").exists()
