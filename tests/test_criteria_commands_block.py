"""Baustein criteria_commands: Regel, wirksame Prüfeinträge und
Befunde der Startprüfung in den Übergaben von materialize."""

from __future__ import annotations

import json
from functools import partial

import pytest

from ki_dev.flow.model import load_flow
from ki_dev.handoff.boundary import handoff_checks
from ki_dev.handoff.options import NO_PREFLIGHT_OPTIONS
from ki_dev.handoff.package import load_package_ops
from ki_dev.handoff.rendering import Rendering, turn_checks
from ki_dev.handoff_limit import REPO_ORIGIN, BaseLimit
from ki_dev.ops.checks.preflight_config import (
    CommandSpec,
    PreflightConfigError,
    PreflightConfigMissing,
    load_preflight_config,
)
from ki_dev.ops.checks.source import resolve_preflight
from ki_dev.ops.context.bead_input import (
    BeadInput,
    BeadInputInvalidError,
    criteria_with_refs,
)
from ki_dev.ops.context.checks import CheckList
from ki_dev.ops.context.criteria_checks import criteria_without_checks
from ki_dev.ops.context.guidelines import GuidelineSection
from ki_dev.runner import cli
from tests.source_helpers import TRANSCRIPTS, verbatim_sources
from tests.test_flow_map_start import (  # noqa: F401
    PASS,
    _review_handoffs,
    _start_materialize,
    _worker_turns,
    project,
)

WRITE = "materialize"
REVIEW = "materialize.review"
NO_GUARDS: frozenset[str] = frozenset()
RULE = "Befehle in den Abnahmekriterien: Jeder Befehl"
PYTEST = CommandSpec(
    "tests", ("python", "-m", "pytest", "tests/x.py"), 60.0,
)
PROFILE = CheckList("`[[tests]]` im Profil", (PYTEST,))
UNCOVERED = (
    "1. [error] `python -m pytest tests/y.py` meldet den Fehler\n"
    "2. `ruff check .` und `tests/z.py` bestehen"
)
MISSING_SOURCE = (
    "[tool.ki-dev.handoff.preflight.checks] in pyproject.toml (fehlt)"
)


def _issue(criteria: str, title: str = "Titel") -> BeadInput:
    return BeadInput(
        id="x-1", title=title, description="D", design="E",
        acceptance_criteria=criteria, source_refs=["a.md#L1-L2"],
        model_tier="mittel",
    )


def _rendering(*issues, checks=PROFILE, limit=None) -> Rendering:
    flow = load_flow("materialize")
    reads = iter(issues)
    section = GuidelineSection("q.yaml", "regel", "Regel")
    return Rendering(
        lambda: next(reads), flow, load_package_ops(flow),
        lambda _turn, _issue: (section,), limit, checks=checks,
        resolve_sources=verbatim_sources,
    )


def _text(state: str, issue: BeadInput, checks=PROFILE) -> str:
    text = _rendering(issue, checks=checks).text(
        state, {}, [], guards=NO_GUARDS, relay=True,
        subagents_locked=False, transcripts=TRANSCRIPTS,
    )
    assert text is not None
    return text


def _block(text: str) -> list[str]:
    """Zeilen des Bausteins bis zur nächsten Leerzeile."""
    lines = text.splitlines()
    start = next(
        i for i, line in enumerate(lines) if line.startswith(RULE)
    )
    end = lines.index("", start)
    return lines[start:end]


def _findings(text: str) -> list[str]:
    block = _block(text)
    head = block.index(
        "Abgleich mit dem aktuellen Stand der Kriterien:"
    )
    return block[head + 1:]


def test_write_handoff_names_rule_and_entries_with_source_and_argv():
    text = _text(WRITE, _issue(""))

    block = _block(text)
    assert "Testpfad in Backticks in `acceptance_criteria` braucht" in (
        "\n".join(block)
    )
    assert "Wirksame Prüfeinträge aus `[[tests]]` im Profil:" in block
    assert "- tests: python -m pytest tests/x.py" in block
    assert _findings(text) == ["- keine Befunde"]


def test_review_handoff_names_uncovered_command_like_start_check():
    issue = _issue("1. [error] `python -m pytest tests/y.py` scheitert")

    findings = _findings(_text(REVIEW, issue))

    expected = criteria_without_checks(issue, PROFILE.commands)
    assert expected == (
        "Kriterium 1: `python -m pytest tests/y.py` "
        "ohne [[tests]]-Eintrag",
    )
    assert findings == [f"- {expected[0]}"]


@pytest.mark.parametrize(
    "criteria",
    ["1. [error] `python -m pytest tests/x.py` besteht",
     "1. [error] Fehler wird gemeldet"],
)
def test_covered_or_no_command_reports_no_findings(criteria):
    assert _findings(_text(REVIEW, _issue(criteria))) == [
        "- keine Befunde"
    ]


def test_several_findings_one_line_each_in_start_check_order():
    issue = _issue(UNCOVERED)

    findings = _findings(_text(REVIEW, issue))

    expected = criteria_without_checks(issue, PROFILE.commands)
    assert len(expected) == 3
    assert findings == [f"- {item}" for item in expected]


def test_findings_show_issue_state_of_each_handoff():
    rendering = _rendering(
        _issue("1. [error] Fehler gemeldet", "Erster Stand"),
        _issue(UNCOVERED, "Zweiter Stand"),
    )

    kwargs = {
        "guards": NO_GUARDS, "relay": True, "subagents_locked": False,
        "transcripts": TRANSCRIPTS,
    }
    write = rendering.text(WRITE, {}, [], **kwargs)
    review = rendering.text(REVIEW, {}, [], **kwargs)

    assert "Erster Stand" in write and "Zweiter Stand" in review
    assert _findings(write) == ["- keine Befunde"]
    assert len(_findings(review)) == 3


def test_missing_table_gives_empty_list_and_every_command_is_finding(
    tmp_path,
):
    flow = load_flow("materialize")
    checks = handoff_checks(
        flow, partial(resolve_preflight, tmp_path, None),
        NO_PREFLIGHT_OPTIONS,
    )
    assert isinstance(checks, PreflightConfigMissing)
    issue = _issue(UNCOVERED)

    text = _text(REVIEW, issue, checks=checks)

    block = _block(text)
    assert f"Wirksame Prüfeinträge aus {MISSING_SOURCE}:" in block
    assert "- keine Einträge" in block
    assert _findings(text) == [
        f"- {item}" for item in criteria_without_checks(issue, ())
    ]
    assert len(_findings(text)) == 3


def test_materialize_run_goes_on_without_table_or_profile_entries(
    tmp_path, project, monkeypatch,  # noqa: F811
):
    (project / "pyproject.toml").unlink()

    def read(*_args):
        if _worker_turns(tmp_path) == 0:
            return _issue("")
        return _issue(UNCOVERED)

    monkeypatch.setattr(cli, "read_issue", read)
    result = _start_materialize(tmp_path, project, [PASS])
    if result.exception:
        raise result.exception

    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "finished"
    (review,) = _review_handoffs(tmp_path)
    assert MISSING_SOURCE in review
    finding = "- Kriterium 2: `ruff check .` ohne [[tests]]-Eintrag"
    assert finding in review


@pytest.mark.parametrize(
    "project_text",
    ["[tool.ki-dev.handoff.preflight]\nchecks = 7\n",
     "[tool.ki-dev.handoff.preflight]\nchecks = []\n"],
)
def test_invalid_table_fails_like_checks_block(tmp_path, project_text):
    (tmp_path / "pyproject.toml").write_text(project_text)
    flow = load_flow("materialize")
    checks = handoff_checks(
        flow, partial(resolve_preflight, tmp_path, None),
        NO_PREFLIGHT_OPTIONS,
    )
    with pytest.raises(PreflightConfigError) as preflight:
        load_preflight_config(tmp_path)

    with pytest.raises(PreflightConfigError) as handoff:
        _text(WRITE, _issue(""), checks=checks)
    with pytest.raises(PreflightConfigError) as block:
        turn_checks({"criteria_commands"}, checks)
    with pytest.raises(PreflightConfigError) as legacy:
        turn_checks({"checks"}, checks)

    assert not isinstance(preflight.value, PreflightConfigMissing)
    assert (
        str(handoff.value) == str(block.value) == str(legacy.value)
        == str(preflight.value)
    )


@pytest.mark.parametrize("state", [WRITE, REVIEW])
def test_gapped_numbering_does_not_stop_handoff(state):
    issue = _issue("1. [error] erst\n3. dann")
    with pytest.raises(BeadInputInvalidError) as invalid:
        criteria_with_refs(issue)

    text = _text(state, issue)

    problems = "; ".join(invalid.value.problems)
    assert _findings(text) == [f"- Abgleich nicht möglich: {problems}"]


def test_checks_block_unchanged_for_missing_table():
    missing = PreflightConfigMissing("fehlt")

    with pytest.raises(PreflightConfigMissing):
        turn_checks({"checks", "criteria_commands"}, missing)
    assert turn_checks({"checks"}, PROFILE) is PROFILE
    assert turn_checks({"criteria"}, missing) is None
    assert turn_checks({"criteria_commands"}, missing) == CheckList(
        MISSING_SOURCE, ()
    )


def test_real_review_handoff_with_real_project_table(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        "[tool.ki-dev.handoff.preflight]\n"
        "corrections = []\n"
        'checks = [{name = "lint", argv = ["ruff", "check", "."], '
        "timeout_s = 30}]\n"
    )
    flow = load_flow("materialize")
    checks = handoff_checks(
        flow, partial(resolve_preflight, tmp_path, None),
        NO_PREFLIGHT_OPTIONS,
    )
    issue = _issue(UNCOVERED)

    limit = BaseLimit(5000, REPO_ORIGIN)
    text = _rendering(issue, checks=checks, limit=limit).text(
        REVIEW, {}, [], guards=NO_GUARDS, relay=True,
        subagents_locked=False, transcripts=TRANSCRIPTS,
    )

    assert isinstance(checks, CheckList)
    block = _block(text)
    assert "- lint: ruff check ." in block
    assert _findings(text) == [
        "- Kriterium 1: `python -m pytest tests/y.py` "
        "ohne [[tests]]-Eintrag",
        "- Kriterium 2: `tests/z.py` ohne [[tests]]-Eintrag",
    ]
    assert "Klasse fix;\nmit ihm kein PASS." in text
