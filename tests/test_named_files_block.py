"""Baustein named_files: Größenmaß des Vorgangs (Zählregel R2) mit den
Schwellen aus ``limits.flow`` in der Schnittprüfung von materialize."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest
from typer.testing import CliRunner

from ki_dev.flow.model import FlowError, load_flow
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.context.named_files import (
    named_file_lines,
    named_file_thresholds,
    named_files,
)
from ki_dev.ops.context.turn_input import TurnInput
from ki_dev.run_store import RunStore
from ki_dev.runner import cli
from tests.test_flow_map_start import (
    PASS,
    _issue,
    _materialize_profile,
)
from tests.test_flow_map_start import project as project_fixture

THRESHOLDS = {"named_files_justify": 15, "named_files_split": 21}
SIZE = "Größenmaß:"


@pytest.fixture
def project(tmp_path, monkeypatch):
    return project_fixture.__wrapped__(tmp_path, monkeypatch)


def _flat(lines) -> str:
    return " ".join(" ".join(lines).split())


def _with_files(count: int) -> BeadInput:
    return BeadInput(
        id="x-1",
        description=" ".join(f"src/f{i}.py" for i in range(count)),
    )


def _block(issue: BeadInput, flow_limits) -> str:
    turn = TurnInput(
        issue, load_flow("materialize"), "cut.review",
        relay=False, subagents_locked=False, flow_limits=flow_limits,
    )
    return _flat(named_file_lines(turn))


# --- Zählung ----------------------------------------------------------


def test_same_name_under_paths_and_fields_counts_once():
    issue = BeadInput(
        description="Ändert src/ki_dev/runner/cli.py.",
        design="cli.py und tests/cli.py; dazu `docs/a.md`.",
        acceptance_criteria="1. other/cli.py bleibt, a.md auch",
    )
    assert named_files(issue) == frozenset({"cli.py", "a.md"})


def test_names_without_counted_suffix_do_not_count():
    issue = BeadInput(
        description="modul.Klasse, datei.rs, ki_dev.flow.model",
        design="happy, v1.2 und x.pyc",
        acceptance_criteria="1. nur run.toml und prof.yml zählen",
    )
    assert named_files(issue) == frozenset({"run.toml", "prof.yml"})


# --- Stufen -----------------------------------------------------------


@pytest.mark.parametrize(
    ("count", "level"),
    [
        (14, "keine"),
        (15, "begründen"),
        (20, "begründen"),
        (21, "kein PASS ohne Schnitt"),
    ],
)
def test_block_names_count_thresholds_and_level(count, level):
    assert _block(_with_files(count), THRESHOLDS) == (
        f"{SIZE} {count} Dateinamen; begründen ab 15, kein "
        f"PASS ohne Schnitt ab 21; Stufe {level}."
    )


def test_without_thresholds_block_names_count_and_no_finding():
    """Erlaubter Ersatzpfad: beide Schwellen fehlen."""
    assert named_file_thresholds({"changes_rounds": 5}) is None
    text = _block(_with_files(30), {"changes_rounds": 5})
    assert text == f"{SIZE} 30 Dateinamen; kein Größenbefund."


@pytest.mark.parametrize(
    ("given", "path"),
    [
        ({"named_files_justify": 15}, "limits.flow.named_files_split"),
        ({"named_files_split": 21}, "limits.flow.named_files_justify"),
        (
            {"named_files_justify": 21, "named_files_split": 21},
            "limits.flow.named_files_split",
        ),
        (
            {"named_files_justify": 22, "named_files_split": 21},
            "limits.flow.named_files_split",
        ),
    ],
)
def test_half_or_crossed_thresholds_are_errors(given, path):
    """Ähnlicher, unzulässiger Fall: kein Ersatz ohne Größenbefund."""
    with pytest.raises(FlowError) as error:
        named_file_thresholds(given)
    message = str(error.value)
    assert message.split(":")[0] == path
    assert "21" not in message and "22" not in message
    with pytest.raises(FlowError):
        _block(_with_files(3), given)


# --- Lauf: Fortsetzung mit geändertem Profil --------------------------


def _sized(*_args):
    return replace(
        _issue(["notizen.md:1"]),
        description="Ändert src/a.py, src/b.py und docs/c.md.",
    )


def _invoke(tmp_path, *args):
    return CliRunner().invoke(
        cli.commands(load_flow("materialize"), tmp_path / "flow.toml"),
        [*args, "--runs-dir", str(tmp_path / "runs")],
    )


def _stopped_before_cut_review(tmp_path, project, monkeypatch):
    """Lauf ohne Schwellen, angehalten an der Aufrufgrenze vor der
    Schnittprüfung."""
    monkeypatch.setattr(cli, "read_issue", _sized)
    path = _materialize_profile(tmp_path, project, [PASS])
    source = path.read_text(encoding="utf-8")
    path.write_text(
        source + "[limits]\nmax_agent_calls = 3\n", encoding="utf-8"
    )
    result = _invoke(
        tmp_path, "start", "x-1", "--profile", str(path),
        "--run-id", "planung",
    )
    status = json.loads(result.stdout)["status"]
    assert status == "stopped", result.output
    return path, source


def _resume_with(tmp_path, path, source, justify, split):
    path.write_text(
        source + "[limits]\nmax_agent_calls = 10\n[flow_limits]\n"
        f"named_files_justify = {justify}\n"
        f"named_files_split = {split}\n",
        encoding="utf-8",
    )
    return _invoke(
        tmp_path, "resume", "planung", "--profile", str(path)
    )


def _cut_reviews(tmp_path) -> list[str]:
    turns = tmp_path / "runs" / "planung" / "handoffs" / "turns"
    return [
        " ".join(item.read_text(encoding="utf-8").split())
        for item in sorted(turns.glob("*-cut_review*.md"))
    ]


def test_resume_uses_thresholds_of_the_changed_profile(
    tmp_path, project, monkeypatch
):
    path, source = _stopped_before_cut_review(
        tmp_path, project, monkeypatch
    )
    assert _cut_reviews(tmp_path) == []
    result = _resume_with(tmp_path, path, source, 2, 3)
    status = json.loads(result.stdout)["status"]
    assert status == "finished", result.output
    (review,) = _cut_reviews(tmp_path)
    assert (
        "begründen ab 2, kein PASS ohne Schnitt ab 3; "
        "Stufe kein PASS ohne Schnitt."
    ) in review


def test_resume_with_crossed_thresholds_halts_with_path(
    tmp_path, project, monkeypatch
):
    path, source = _stopped_before_cut_review(
        tmp_path, project, monkeypatch
    )
    before = RunStore(tmp_path / "runs", "planung").load_record()
    result = _resume_with(tmp_path, path, source, 7, 4)
    assert result.exit_code == 2
    assert "limits.flow.named_files_split:" in result.output
    assert "7" not in result.output.split("limits.flow")[1]
    after = RunStore(tmp_path / "runs", "planung").load_record()
    assert after["limits"] == before["limits"]
    assert after["status"] == "stopped"
    assert _cut_reviews(tmp_path) == []
