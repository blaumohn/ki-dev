"""Basisgrenze je Ablauf: ``[handoff] base_max_chars`` in der
Ablaufdatei geht der Grenze des Repos vor (ki-dev-ablauf-8vqk)."""

import json
import shutil
from pathlib import Path

import pytest

from ki_dev.flow.model import (
    FlowError,
    load_flow_file,
    parse_flow,
    read_raw,
)
from ki_dev.flow.templates import SHIPPED
from ki_dev.handoff import projection
from ki_dev.handoff.boundary import guideline_choice
from ki_dev.handoff.package import load_package_ops
from ki_dev.handoff.projection import Request, step_output
from ki_dev.handoff_limit import HandoffBaseTooLongError
from ki_dev.ops.context.bead_input import BeadInput
from tests.fake_bd_command import BdScript
from tests.start_input_helpers import (
    investigate_profile,
    record_calls,
    set_refs,
    start_flow,
)
from tests.test_start_inputs import without_setup, work  # noqa: F401

FLOW_ORIGIN = "reading.toml: handoff.base_max_chars"
REPO_ORIGIN = "tool.ki-dev.handoff.base_max_chars"

CHART = '''\
name = "reading"
ops = "./reading"

[roles.reader]
beads = "none"
worktree = "read"

[vocabulary]
kinds = ["work", "final"]

[state.read]
kind = "work"
operation = [{ do = "turn", template = "read", role = "reader" }]

[state.finished]
kind = "final"

[statechart.states.read]
initial = true
transitions = [{ event = "done", target = "finished" }]

[statechart.states.finished]
final = true
'''


def _handoff_table(value) -> str:
    return f"\n[handoff]\nbase_max_chars = {value}\n"


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """Repo mit Grenze 5000; der Ablauf liegt unter ``pakete``."""
    (tmp_path / "pyproject.toml").write_text(
        "[tool.ki-dev.handoff]\nbase_max_chars = 5000\n",
        encoding="utf-8",
    )
    root = tmp_path / "pakete"
    (root / "templates" / "reading").mkdir(parents=True)
    (root / "templates" / "reading" / "read.txt").write_text(
        "Auftrag ${bead}\n", encoding="utf-8"
    )
    (root / "reading.py").write_text(
        '"""Paket reading: nur Gerüstbausteine."""\n', encoding="utf-8"
    )
    shutil.copytree(
        Path(str(SHIPPED.joinpath("templates", "review"))),
        root / "templates" / "review",
    )
    monkeypatch.chdir(tmp_path)
    return root


def _chart(root: Path, handoff: str = "") -> Path:
    path = root / "reading.toml"
    path.write_text(CHART + handoff, encoding="utf-8")
    return path


def _render(monkeypatch, path: Path, title: str) -> str:
    """Echtes ``load_flow_file`` und ``step_output``; nur der Bead
    kommt ohne ``bd``."""
    issue = BeadInput(id="x-1", title=title, description="D")
    monkeypatch.setattr(projection, "read_issue", lambda *_: issue)
    flow = load_flow_file(path)
    output = step_output(
        Request("x-1", "read"), flow, load_package_ops(flow),
        guideline_choice(flow, BeadInput()),
    )
    return output.text


def _title_for(monkeypatch, path: Path, size: int) -> str:
    """Titel, mit dem die Basis genau ``size`` Zeichen hat."""
    fixed = len(_render(monkeypatch, path, "T")) - 1
    return "T" * (size - fixed)


# --- Rendering ------------------------------------------------------


def test_flow_limit_renders_a_handoff_above_the_repo_limit(
    repo, monkeypatch,
):
    path = _chart(repo, _handoff_table(20000))
    title = _title_for(monkeypatch, path, 12000)
    assert len(_render(monkeypatch, path, title)) == 12000


def test_flow_without_handoff_keeps_the_repo_limit(repo, monkeypatch):
    path = _chart(repo, _handoff_table(20000))
    title = _title_for(monkeypatch, path, 5001)
    _chart(repo)
    with pytest.raises(HandoffBaseTooLongError) as caught:
        _render(monkeypatch, path, title)
    assert (caught.value.actual, caught.value.limit) == (5001, 5000)


def test_over_the_flow_limit_names_the_flow_origin(repo, monkeypatch):
    path = _chart(repo, _handoff_table(20000))
    title = _title_for(monkeypatch, path, 20001)
    with pytest.raises(HandoffBaseTooLongError) as caught:
        _render(monkeypatch, path, title)
    diagnosis = str(caught.value)
    assert f"Grenze 20000 ({FLOW_ORIGIN})" in diagnosis
    assert "keine Kürzung" in diagnosis
    assert REPO_ORIGIN not in diagnosis


def test_over_the_repo_limit_names_the_repo_origin(repo, monkeypatch):
    path = _chart(repo)
    with pytest.raises(HandoffBaseTooLongError) as caught:
        _render(monkeypatch, path, "T" * 6000)
    diagnosis = str(caught.value)
    assert f"Grenze 5000 ({REPO_ORIGIN})" in diagnosis
    assert "handoff.base_max_chars)" in diagnosis
    assert FLOW_ORIGIN not in diagnosis


# --- Laden ----------------------------------------------------------


def test_statechart_flow_carries_its_limit(repo):
    assert load_flow_file(
        _chart(repo, _handoff_table(20000))
    ).base_max_chars == 20000
    assert load_flow_file(_chart(repo)).base_max_chars is None


def _pattern(root: Path, handoff: str) -> Path:
    """Musterablauf mit Phasen-feedback (``investigate``: 2000)."""
    path = root / "investigate.toml"
    path.write_text(_investigate() + handoff, encoding="utf-8")
    return path


def _investigate() -> str:
    return SHIPPED.joinpath("investigate.toml").read_text(
        encoding="utf-8"
    )


def test_pattern_flow_carries_its_limit(repo):
    flow = load_flow_file(_pattern(repo, _handoff_table(20000)))
    assert flow.base_max_chars == 20000
    assert flow.phase_feedback == {"investigate": {"write": 2000}}


INVALID = ["0", "-3", "5000.0", "true", '"20000"']


@pytest.mark.parametrize("value", INVALID)
def test_invalid_value_fails_loading_with_field_path(repo, value):
    with pytest.raises(FlowError) as caught:
        load_flow_file(_chart(repo, _handoff_table(value)))
    assert "handoff.base_max_chars" in str(caught.value)


@pytest.mark.parametrize("value", INVALID)
def test_invalid_value_fails_pattern_flow_before_feedback(repo, value):
    """Der Vergleich mit dem Phasen-feedback darf nicht vorher an einem
    falschen Typ scheitern (TypeError)."""
    with pytest.raises(FlowError) as caught:
        load_flow_file(_pattern(repo, _handoff_table(value)))
    message = str(caught.value)
    assert "investigate.toml: handoff.base_max_chars" in message


@pytest.mark.parametrize("make", [_chart, _pattern])
def test_unknown_key_in_handoff_fails_loading(repo, make):
    table = "\n[handoff]\nbase_max_chars = 20000\nblocks = 1\n"
    with pytest.raises(FlowError) as caught:
        load_flow_file(make(repo, table))
    assert "handoff: unbekannter Schlüssel" in str(caught.value)


def test_phase_feedback_is_compared_with_the_flow_limit(repo):
    text = _investigate()
    raised = text.replace("write = 2000", "write = 6000")
    assert raised != text
    path = repo / "investigate.toml"
    path.write_text(raised + _handoff_table(20000), encoding="utf-8")
    flow = load_flow_file(path)
    assert flow.phase_feedback == {"investigate": {"write": 6000}}
    path.write_text(raised, encoding="utf-8")
    with pytest.raises(FlowError) as caught:
        load_flow_file(path)
    message = str(caught.value)
    assert f"base_max_chars 5000 sein ({REPO_ORIGIN})" in message


def test_phase_feedback_over_the_flow_limit_names_the_flow(repo):
    path = _pattern(repo, _handoff_table(2000))
    with pytest.raises(FlowError) as caught:
        load_flow_file(path)
    assert (
        "base_max_chars 2000 sein "
        "(investigate.toml: handoff.base_max_chars)"
    ) in str(caught.value)


# --- Start ----------------------------------------------------------


@pytest.mark.usefixtures("without_setup")
def test_start_with_flow_limit_passes_over_the_repo_limit(
    tmp_path, work, monkeypatch,  # noqa: F811
):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    fake = tmp_path / "fake"
    fake.mkdir()
    BdScript(fake, stdout='[{"id": "x-2"}]').install(monkeypatch)
    set_refs(monkeypatch, "bd:2")
    calls = record_calls(monkeypatch)
    path = investigate_profile(tmp_path, work)
    flow = parse_flow(
        read_raw("investigate") | {"handoff": {"base_max_chars": 20000}}
    )
    config = work / "pyproject.toml"
    text = config.read_text(encoding="utf-8")
    config.write_text(
        f"{text}[tool.ki-dev.handoff]\nbase_max_chars = 10\n",
        encoding="utf-8",
    )

    result = start_flow(tmp_path, flow, path)

    assert "Basisübergabe zu lang" not in result.output
    assert calls, (result.output, result.exception)
    status = json.loads(result.stdout)
    assert status["status"] != "stopped", status
