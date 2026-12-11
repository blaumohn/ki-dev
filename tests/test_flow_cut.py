"""materialize, Phase ``cut``: Kanten, Rollen, Sitzungen und
Übergaben des ausgelieferten Ablaufs. Ob ein Agent richtig schneidet,
prüft kein Test."""

import json
from dataclasses import replace
from pathlib import Path

import pytest
from typer.testing import CliRunner

from ki_dev.flow.model import load_flow
from ki_dev.handoff.boundary import guideline_choice
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.runner import cli
from ki_dev.runner.turns import declared_turns
from tests.test_flow_map_start import (
    PASS,
    _issue,
    _materialize_profile,
    _profile,
    _start_materialize,
    _worker_turns,
)
from tests.test_flow_map_start import project as project_fixture
from tests.test_flow_two_phases import run_flow
from tests.turn_helpers import render_base_handoff, render_review_turn

REPO = Path(__file__).resolve().parents[1]
ISSUE = BeadInput(
    id="x-1", title="Kurz", description="A", design="D",
    acceptance_criteria="1. [error] F", source_refs=["a.md#L1-L2"],
)
CHECK_RULE = "Befehle in den Abnahmekriterien: Jeder Befehl"
PER_CHILD = (
    "e Kind (`bd children {bead}`) `ki-dev -f implement start KIND`, "
    "ohne Kinder `ki-dev -f implement start {bead}`"
)


@pytest.fixture
def project(tmp_path, monkeypatch):
    return project_fixture.__wrapped__(tmp_path, monkeypatch)


def _flat(text: str) -> str:
    return " ".join(text.split())


def _handoff(state: str) -> str:
    return _flat(render_base_handoff(ISSUE, state, relay=False))


def _again() -> str:
    issue = replace(ISSUE, model_tier="mittel")
    return _flat(
        render_review_turn(issue, "cut", None, None, pass_allowed=True)
    )


def test_materialize_has_the_phases_materialize_and_cut():
    assert load_flow("materialize").phases == ("materialize", "cut")


@pytest.mark.parametrize(
    ("source", "event", "target"),
    [
        ("materialize.review", "PASS", "cut"),
        ("materialize.decision", "accept", "cut"),
        ("cut.review", "PASS", "finished"),
        ("cut.decision", "accept", "finished"),
    ],
)
def test_phase_exits_reset_counters(source, event, target):
    (edge,) = load_flow("materialize").candidates(source, event)
    assert edge.target == target
    assert "reset_review_counters" in edge.actions


def test_cut_review_role_only_reads():
    role = load_flow("materialize").roles["cut_review"]
    assert (role["beads"], role["worktree"]) == ("read", "read")


def test_start_without_cut_review_halts_before_effects(
    tmp_path, project, monkeypatch
):
    """[review] wird nicht für die fehlende Rolle übernommen."""

    def forbidden(*_args, **_kwargs):
        pytest.fail("Ungültiges Profil darf keine Wirkung starten")

    for name in ("read_issue", "_finalizer", "executors"):
        monkeypatch.setattr(cli, name, forbidden)
    result = CliRunner().invoke(
        cli.commands(load_flow("materialize"), tmp_path / "flow.toml"),
        [
            "start", "x-1",
            "--profile", str(_profile(tmp_path, project)),
            "--run-id", "planung",
            "--runs-dir", str(tmp_path / "runs"),
        ],
    )
    assert result.exit_code == 2, result.output
    assert "cut_review: required" in result.output
    assert not (tmp_path / "runs").exists()


def _script(*cut_reviews):
    fixes = cut_reviews.count("fix")
    return {
        "materialize": ["done"],
        "materialize.review": ["PASS"],
        "cut": ["done"],
        "cut.review": list(cut_reviews),
        "cut.correction": ["done"] * fixes,
    }


def test_run_keeps_writer_session_and_separates_cut_review(tmp_path):
    result, calls, _, _ = run_flow(
        load_flow("materialize"), tmp_path, _script("fix", "PASS")
    )

    assert result["status"] == result["state"] == "finished"
    assert calls == [
        ("materialize", "worker", None),
        ("materialize.review", "review", None),
        ("cut", "worker", "worker-1"),
        ("cut.review", "cut_review", None),
        ("cut.correction", "worker", "worker-1"),
        ("cut.review", "cut_review", "cut_review-1"),
    ]


def test_inseparable_cut_halts_without_correction(tmp_path):
    result, calls, _, _ = run_flow(
        load_flow("materialize"), tmp_path, _script("decision")
    )

    assert result["state"] == "cut.decision"
    assert result["status"] != "finished"
    assert calls[-1][0] == "cut.review"


def test_write_handoff_asks_for_children():
    text = _handoff("cut")
    for part in (
        "`bd create --parent BEAD`",
        "`description`, `design` und `acceptance_criteria`",
        "metadata.handoff.model_tier",
        "(klein, mittel, groß)",
        "metadata.handoff.parent_context",
        "Kein Schnitt nötig: done ohne Kinder.",
        "Teile nicht trennbar: blocked mit Begründung.",
        "Kein close, keine Statusänderung.",
    ):
        assert part in text


@pytest.mark.parametrize("state", ["cut", "cut.review"])
def test_handoffs_show_check_rule_and_entries(state):
    text = _handoff(state)
    assert CHECK_RULE in text
    assert "Wirksame Prüfeinträge aus Testprofil" in text
    assert "smoke" in text


def test_review_handoff_maps_verdicts_and_checks_children():
    text = _handoff("cut.review")
    assert "auch: kein Schnitt nötig" not in text
    for part in (
        "- Schnitt tragfähig: PASS",
        "- Stufe begründen: PASS nur mit Begründung der Schnittwahl im "
        "design, sonst fix",
        "- Stufe kein PASS ohne Schnitt: „kein Schnitt nötig“ ist fix",
        "- zu grob: fix",
        "- zu fein: decision",
        "- untrennbar: decision",
        "Befehle und Testpfade in Backticks in den Kriterien der "
        "Kinder selbst gegen die Prüfeinträge",
        "Ein fehlender Eintrag ist ein Befund fix.",
    ):
        assert part in text


def test_second_review_keeps_the_mapping():
    text = _again()
    assert "zu grob oder fehlender Prüfeintrag ist fix" in text
    assert "zu fein oder untrennbar ist decision" in text


@pytest.mark.parametrize("state", ["materialize", "materialize.review"])
def test_materialize_handoffs_hold_no_split_proposal(state):
    text = _handoff(state)
    for part in ("Teilungsvorschlag", "Übergröße", "nötige Teilung"):
        assert part not in text


@pytest.mark.parametrize(
    ("source", "event"),
    [("cut.review", "PASS"), ("cut.decision", "accept")],
)
def test_exit_hints_name_implement_per_child(source, event):
    (edge,) = load_flow("materialize").candidates(source, event)
    assert PER_CHILD in edge.hint


def test_cut_needs_no_guideline_entries_in_repo_sources(monkeypatch):
    monkeypatch.chdir(REPO)
    flow = load_flow("materialize")
    choose = guideline_choice(flow, BeadInput())
    turns = [
        turn for turn in declared_turns(flow)
        if str(turn.key).startswith("cut.")
    ]
    assert turns
    for turn in turns:
        assert "guidelines" not in turn.context
        assert choose(turn, BeadInput()) == ()


def _loses_after_cut_write(tmp_path, missing):
    """Vollständiger Bead, bis die Schreibsitzung von cut (zweiter
    Worker-Zug) ``missing`` entfernt."""

    def read(*_args):
        issue = _issue(["notizen.md:1"])
        if _worker_turns(tmp_path) < 2:
            return issue
        return replace(issue, **{missing: None})

    return read


@pytest.mark.parametrize(
    ("missing", "path"),
    [
        ("design", "design"),
        ("acceptance_criteria", "acceptance_criteria"),
        ("model_tier", "metadata.handoff.model_tier"),
    ],
)
def test_incomplete_bead_is_refused_at_cut_review(
    tmp_path, project, monkeypatch, missing, path
):
    monkeypatch.setattr(
        cli, "read_issue", _loses_after_cut_write(tmp_path, missing)
    )
    result = _start_materialize(tmp_path, project, [PASS])
    assert result.exit_code == 2, result.output
    assert path in json.loads(result.stdout)["reason"]
    assert _worker_turns(tmp_path) == 2
    turns = tmp_path / "runs" / "planung" / "handoffs" / "turns"
    assert list(turns.glob("*-cut_review*.md")) == []


def test_mock_run_passes_both_reviews(tmp_path, project, monkeypatch):
    monkeypatch.setattr(
        cli, "read_issue", lambda *_: _issue(["notizen.md:1"])
    )
    result = _start_materialize(tmp_path, project, [PASS])
    assert json.loads(result.stdout)["status"] == "finished"
    turns = tmp_path / "runs" / "planung" / "handoffs" / "turns"
    (review,) = turns.glob("*-cut_review*.md")
    assert "Reviewziel: cut" in review.read_text(encoding="utf-8")


SIZE = "Größenmaß:"


def test_review_handoff_without_limits_shows_no_size_finding():
    text = _handoff("cut.review")
    assert f"{SIZE} 0 Dateinamen; kein Größenbefund." in text
    assert "kein PASS ohne Schnitt ab" not in text


@pytest.mark.parametrize(
    "state", ["cut", "materialize", "materialize.review"]
)
def test_other_handoffs_hold_no_size_block(state):
    assert SIZE not in _handoff(state)


@pytest.mark.parametrize(
    "name", ["map", "graph", "implement", "investigate", "materialize"]
)
def test_only_the_cut_review_declares_the_size_block(name):
    holders = {
        str(turn.key) for turn in declared_turns(load_flow(name))
        if "named_files" in turn.context
    }
    expected = {"cut.review"} if name == "materialize" else set()
    assert holders == expected


def _sized(*_args):
    return replace(
        _issue(["notizen.md:1"]),
        description="Ändert src/a.py und docs/b.md.",
        design="a.py, c.toml und tests/test_a.py",
    )


def test_started_run_hands_size_and_level_to_cut_review(
    tmp_path, project, monkeypatch
):
    monkeypatch.setattr(cli, "read_issue", _sized)
    path = _materialize_profile(tmp_path, project, [PASS])
    with path.open("a", encoding="utf-8") as profile:
        profile.write(
            "[flow_limits]\nnamed_files_justify = 3\n"
            "named_files_split = 5\n"
        )
    result = _run_profile(tmp_path, path)
    status = json.loads(result.stdout)["status"]
    assert status == "finished", result.output
    turns = tmp_path / "runs" / "planung" / "handoffs" / "turns"
    (review,) = turns.glob("*-cut_review*.md")
    assert (
        f"{SIZE} 4 Dateinamen; begründen ab 3, kein PASS ohne "
        "Schnitt ab 5; Stufe begründen."
    ) in _flat(review.read_text(encoding="utf-8"))
    for other in turns.glob("*.md"):
        if "cut_review" not in other.name:
            assert SIZE not in other.read_text(encoding="utf-8")


def test_start_halts_before_first_call_on_crossed_thresholds(
    tmp_path, project, monkeypatch
):
    monkeypatch.setattr(cli, "read_issue", _sized)
    path = _materialize_profile(tmp_path, project, [PASS])
    with path.open("a", encoding="utf-8") as profile:
        profile.write(
            "[flow_limits]\nnamed_files_justify = 21\n"
            "named_files_split = 15\n"
        )
    result = _run_profile(tmp_path, path)
    assert result.exit_code == 2
    assert "limits.flow.named_files_split:" in result.output
    assert "21" not in result.output and "15" not in result.output
    assert _worker_turns(tmp_path) == 0


def _run_profile(tmp_path, path):
    return CliRunner().invoke(
        cli.commands(load_flow("materialize"), tmp_path / "flow.toml"),
        [
            "start", "x-1", "--profile", str(path),
            "--run-id", "planung", "--runs-dir", str(tmp_path / "runs"),
        ],
    )
