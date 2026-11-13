"""Gespeicherte manuelle Laufgrenzen: ungültig heißt Exit 2."""

import json

import pytest

from ki_dev.flow_ops.review import baseline
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.run_paths import default_runs_dir
from ki_dev.step.package import Call
from tests.checks_empty_fixtures import git, project
from tests.fake_bd_command import BdScript
from tests.test_step_cli import FULL
from tests.turn_helpers import flow_step


@pytest.fixture
def saved_base(tmp_path, tmp_path_factory, monkeypatch):
    base = project(tmp_path)
    BdScript(
        tmp_path_factory.mktemp("bd"), stdout=json.dumps([FULL]),
    ).install(monkeypatch)
    monkeypatch.chdir(tmp_path)
    result = flow_step("implement_review", "x-1", "implement")
    assert result.exit_code == 0, result.stderr
    path, = (default_runs_dir(tmp_path) / "manual-baselines").glob(
        "*.json"
    )
    assert json.loads(path.read_text()) == base
    return tmp_path, path, base


@pytest.mark.parametrize("value", [
    None, False, 7, 1.5, [], "", "  ", {},
    {"git": "abc"},
    {"git": "abc", "beads": None},
    {"git": [], "beads": "abc"},
    {"git": {"value": 7}, "beads": "abc"},
    {"git": "abc", "beads": {"value": []}},
    {"git": {"medium": "beads", "value": "abc"}, "beads": "def"},
])
def test_invalid_saved_base_exits_2_without_head_fallback(
    saved_base, monkeypatch, value,
):
    root, path, original_base = saved_base
    (root / "result.txt").write_text("result\n")
    git(root, "commit", "-qam", "result")
    assert not git(root, "diff", "HEAD")
    assert git(root, "diff", original_base)
    path.write_text(json.dumps(value))
    (root / "done.json").write_text("{}")

    def forbidden(*args):
        raise AssertionError("Keine Ersatzbasis aus HEAD erfassen")

    monkeypatch.setattr(baseline, "resolve_run_base", forbidden)
    result = flow_step(
        "implement_review", "x-1", "implement",
        "implement=done.json",
    )
    assert result.exit_code == 2, result.stderr
    assert "Ungültige gespeicherte Laufbasis" in result.stderr
    assert str(path) in result.stderr
    assert result.stdout == ""
    assert not (root / "checked").exists()
    assert json.loads(path.read_text()) == value


@pytest.mark.parametrize("form", ["commit", "plain", "encoded"])
def test_supported_saved_base_formats_remain_usable(saved_base, form):
    root, path, git_base = saved_base
    if form == "commit":
        value = git_base
    elif form == "plain":
        value = {"git": git_base, "beads": "dolt-base"}
    else:
        value = {
            "git": {"medium": "git", "value": git_base},
            "beads": {"medium": "beads", "value": "dolt-base"},
        }
    path.write_text(json.dumps(value))
    (root / "result.txt").write_text("result\n")
    git(root, "commit", "-qam", "result")
    call = Call(
        BeadInput(id="x-1"), position="implement", answered=True,
    )
    assert baseline.initial_run_base(call, "implement") == value
