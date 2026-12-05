"""materialize: Eine Ablehnung durch bd erreicht über die Rückmeldung
das Review; was der Schreibagent und das Review dann tun, steht in den
Übergaben. Ob ein Agent die Regeln befolgt, prüft kein Test."""

import json

import pytest
from typer.testing import CliRunner

from ki_dev.flow.model import load_flow
from ki_dev.runner import cli
from tests.test_flow_map_start import (
    FIX,
    PASS,
    _add_cut_review,
    _profile,
    _review_handoffs,
    _written,
)
from tests.test_flow_map_start import project as project_fixture
from tests.test_review_base_size import (
    FIXED_MAX_CHARS,
    ISSUE,
    MARGIN,
)
from tests.turn_helpers import render_base_handoff

HEADER = (
    "Rückmeldung des Schreibagenten "
    "(unbestätigte Aussage, nicht geprüft;"
)
REVIEW_RULE = (
    "Nennt die Rückmeldung eine Ablehnung wegen der Länge, prüfe die\n"
    "Reaktion gegen Auftrag und Quellen: Inhalt gekürzt "
    "oder im falschen Feld\n"
    "ist fix, nötige Teilung ist decision; gilt eins davon: kein PASS."
)
WRITE_RULE = (
    "Beachte Fehler von bd: Lehnt bd ein Feld ab, folge dem Hinweis, "
    "den bd\n"
    "ausgibt; nie nur kürzen. Zitiere die Meldung in feedback. Muss "
    "geteilt\n"
    "werden, antworte blocked."
)


@pytest.fixture
def project(tmp_path, monkeypatch):
    work = project_fixture.__wrapped__(tmp_path, monkeypatch)
    monkeypatch.setattr(cli, "read_issue", _written(tmp_path))
    return work


def _start(tmp_path, project, writes, reviews=(PASS,)):
    """Lauf über die CLI mit den Antworten beider Mock-Rollen;
    ``writes`` endet bei beendetem Lauf mit der von Phase cut."""
    path = _profile(tmp_path, project)
    source = path.read_text(encoding="utf-8")
    for old, answers in (
        (["{}"], writes),
        ([json.dumps(PASS)], reviews),
    ):
        encoded = [
            item if isinstance(item, str) else json.dumps(item)
            for item in answers
        ]
        source = source.replace(
            f"answers = {json.dumps(old)}",
            f"answers = {json.dumps(encoded)}",
        )
    path.write_text(source, encoding="utf-8")
    _add_cut_review(path)
    return CliRunner().invoke(
        cli.commands(load_flow("materialize"), tmp_path / "flow.toml"),
        [
            "start", "x-1", "--profile", str(path),
            "--run-id", "planung",
            "--runs-dir", str(tmp_path / "runs"),
        ],
    )


def _finished(result):
    if result.exception:
        raise result.exception
    assert json.loads(result.stdout)["status"] == "finished"


def test_first_review_shows_feedback_and_rule_once(tmp_path, project):
    writes = [{"feedback": "bd: zu lang"}, {}]
    _finished(_start(tmp_path, project, writes))
    (review,) = _review_handoffs(tmp_path)
    assert HEADER in review
    assert "| bd: zu lang" in review
    assert review.count(REVIEW_RULE) == 1


def test_first_review_without_feedback_has_no_block_and_no_rule(
    tmp_path, project
):
    _finished(_start(tmp_path, project, [{}, {}]))
    (review,) = _review_handoffs(tmp_path)
    assert HEADER not in review
    assert "Ablehnung wegen der Länge" not in review


@pytest.mark.parametrize(
    ("correction", "rules"), [({"feedback": "NEU"}, 1), ({}, 0)]
)
def test_second_review_follows_feedback_of_correction(
    tmp_path, project, correction, rules
):
    writes = [{"feedback": "ALT"}, correction, {}]
    _finished(_start(tmp_path, project, writes, [FIX, PASS]))
    first, second = _review_handoffs(tmp_path)
    assert "| ALT" in first
    assert "ALT" not in second
    assert second.count(REVIEW_RULE) == rules
    assert second.count(HEADER) == rules
    assert second.count("| NEU") == rules


def test_write_handoff_holds_write_rule_once_with_distance():
    handoff = render_base_handoff(ISSUE, "materialize", relay=False)
    assert handoff.count(WRITE_RULE) == 1
    assert len(handoff) <= int(FIXED_MAX_CHARS * MARGIN) - 100


def test_blocked_writer_halts_and_human_sees_feedback(
    tmp_path, project
):
    answer = {"event": "blocked", "feedback": "bd: zu lang, teilen"}
    result = _start(tmp_path, project, [answer])
    assert result.exit_code == 0, result.output
    document = json.loads(result.stdout)
    assert document["status"] == "awaiting_input"
    assert document["state"] == "materialize.blocked"
    inbox = tmp_path / "runs" / "planung" / "inbox"
    (human,) = inbox.glob("*-human-*.input.md")
    assert "| bd: zu lang, teilen" in human.read_text(encoding="utf-8")
    assert _review_handoffs(tmp_path) == []


def test_feedback_of_1000_chars_is_shown_in_full(tmp_path, project):
    feedback = "x" * 1000
    _finished(_start(tmp_path, project, [{"feedback": feedback}, {}]))
    (review,) = _review_handoffs(tmp_path)
    assert f"| {feedback}\n" in review


def test_feedback_of_1001_chars_is_rejected(tmp_path, project):
    result = _start(tmp_path, project, [{"feedback": "x" * 1001}])
    assert json.loads(result.stdout)["state"] == "materialize"
    records = "".join(
        path.read_text(encoding="utf-8", errors="replace")
        for path in (tmp_path / "runs" / "planung").rglob("*")
        if path.is_file()
    )
    assert "Schreibantwort ungültig: feedback: maxLength" in records
    assert _review_handoffs(tmp_path) == []


def test_missing_criteria_stop_before_review_despite_feedback(
    tmp_path, project, monkeypatch
):
    monkeypatch.setattr(
        cli, "read_issue", _written(tmp_path, complete=False)
    )
    result = _start(tmp_path, project, [{"feedback": "bd: zu lang"}])
    document = json.loads(result.stdout)
    assert result.exit_code == 2, result.output
    assert "acceptance_criteria" in document["reason"]
    assert _review_handoffs(tmp_path) == []
