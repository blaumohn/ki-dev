"""Validierung gespeicherter manueller Laufgrenzen."""

import json

import pytest

from ki_dev.flow_ops.review import baseline
from ki_dev.handoff.package import Call
from ki_dev.ops.checks.preflight import PreflightConfigError
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.run_paths import default_runs_dir
from tests.checks_empty_fixtures import git, project
from tests.fake_bd_command import BdScript
from tests.handoff_fixtures import FULL
from tests.turn_helpers import project_turn, write_done


@pytest.fixture
def saved_base(tmp_path, tmp_path_factory, monkeypatch):
    base = project(tmp_path)
    BdScript(
        tmp_path_factory.mktemp("bd"), stdout=json.dumps([FULL]),
    ).install(monkeypatch)
    monkeypatch.chdir(tmp_path)
    result = project_turn('implement', 'implement')
    assert result.exit_code == 0, result.text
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
def test_invalid_saved_base_is_rejected_without_head_fallback(
    saved_base, monkeypatch, value,
):
    root, path, original_base = saved_base
    (root / "result.txt").write_text("result\n")
    git(root, "commit", "-qam", "result")
    assert not git(root, "diff", "HEAD")
    assert git(root, "diff", original_base)
    path.write_text(json.dumps(value))

    def forbidden(*args):
        raise AssertionError("Keine Ersatzbasis aus HEAD erfassen")

    monkeypatch.setattr(baseline, "resolve_run_base", forbidden)
    with pytest.raises(PreflightConfigError) as caught:
        write_done("implement")
    assert "Ungültige gespeicherte Laufbasis" in str(caught.value)
    assert str(path) in str(caught.value)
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
