"""Projektion eines eigenen Ablaufpakets mit drei Rollen."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import ClassVar

import pytest

from ki_dev.flow.model import FlowError, load_flow_file
from ki_dev.flow.templates import text
from ki_dev.handoff import projection
from ki_dev.handoff.package import AnswerError, load_package_ops
from ki_dev.handoff.rendering import InputMissingError
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.runner.limits import EMPTY_FLOW_SCHEMA
from ki_dev.runner.protocol import RunModel
from tests.turn_helpers import project_turn

# Drei Rollen: work schreibt einen Bericht, summary fasst ihn
# zusammen (braucht report aus work), check prüft.
_FLOW = """
name = "entwurf"
start = "work"
final = ["finished"]
templates = "review"
ops = "tests.test_package_projection"

[roles.worker]
beads = "none"
worktree = "write"

[roles.writer]
beads = "none"
worktree = "write"

[roles.checker]
beads = "none"
worktree = "write"

[vocabulary]
kinds = ["work", "final"]
events = ["ready"]
operations = ["turn"]

[[state]]
id = "work"
kind = "work"
operation = [{ do = "turn", template = "local", role = "worker" }]

[[state]]
id = "summary"
kind = "work"

[[state.operation]]
do = "turn"
template = "role-map"
role = "writer"
input = { report = "work" }

[[state]]
id = "check"
kind = "work"
operation = [{ do = "turn", template = "role-graph", role = "checker" }]

[[state]]
id = "finished"
kind = "final"

[[transition]]
source = "work"
event = "ready"
target = "summary"

[[transition]]
source = "summary"
event = "ready"
target = "check"

[[transition]]
source = "check"
event = "ready"
target = "finished"
"""


@dataclass
class DraftOps:
    """Ops des Testpakets: jede Antwort ist ein JSON-Objekt, seine
    Felder werden Laufdaten, das Ereignis heißt ``ready``."""

    model: type[RunModel] = RunModel
    flow_limits: ClassVar[dict] = {}
    flow_limits_schema: ClassVar[dict] = EMPTY_FLOW_SCHEMA

    output_schemas: ClassVar[dict] = dict.fromkeys(
        ("work", "summary", "check"), {"type": "object"}
    )

    def catalog(self, _call):
        return {}

    def read(self, _call, handoff, raw):
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise AnswerError(
                f"Antwort in {handoff.state}: kein Objekt"
            )
        return value, "ready"

    def subject(self, base, _data, _path):
        return base

    def review(self, _state):
        return False


def package_ops(_flow):
    return DraftOps()


@pytest.fixture
def flow_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    issue = BeadInput(id="x-1", title="Titel", description="D")
    monkeypatch.setattr(projection, "read_issue", lambda *_: issue)
    path = tmp_path / "entwurf.toml"
    path.write_text(_FLOW, encoding="utf-8")
    # Vorlagen liegen neben der Ablaufdatei, nicht im Gerüst.
    templates = tmp_path / "templates" / "review"
    templates.mkdir(parents=True)
    for name in ("local", "role-map", "role-graph"):
        (templates / f"{name}.txt").write_text(
            text("review", name), encoding="utf-8"
        )
    return path


def test_without_answer_prints_the_handoff_of_the_state(flow_file):
    result = project_turn(str(flow_file), "work")
    assert result.exit_code == 0, result.text
    assert result.text.startswith("Schritt: local")


def test_answer_takes_the_edge_and_prints_the_next_handoff(flow_file):
    result = project_turn(
        str(flow_file), "work", (("work", '{"report": "R"}'),)
    )
    assert result.exit_code == 0, result.text
    assert result.text.startswith("Schritt: map")


def test_missing_declared_input_names_name_and_origin(flow_file):
    with pytest.raises(InputMissingError) as caught:
        project_turn(str(flow_file), "summary")
    assert "summary braucht report (aus work" in str(caught.value)
    assert "(aus work)" in str(caught.value)


def test_earlier_answer_supplies_the_declared_input(flow_file):
    alone = project_turn(
        str(flow_file), "summary", (("work", '{"report": "R"}'),)
    )
    assert alone.exit_code == 0, alone.text
    assert alone.text.startswith("Schritt: map")
    answered = project_turn(
        str(flow_file), "summary",
        (("summary", "{}"), ("work", '{"report": "R"}')),
    )
    assert answered.exit_code == 0, answered.text
    assert answered.text.startswith("Schritt: graph")


def test_answer_needs_no_input_of_its_own_handoff(flow_file):
    """Die Eingabe gilt für die Übergabe von summary, nicht für ihre
    Antwort: die gab ein früherer Aufruf aus."""
    result = project_turn(
        str(flow_file), "summary", (("summary", "{}"),)
    )
    assert result.exit_code == 0, result.text
    assert result.text.startswith("Schritt: graph")


def test_last_answer_ends_the_flow(flow_file):
    result = project_turn(str(flow_file), "check", (("check", "{}"),))
    assert result.exit_code == 0, result.text
    assert result.text == "Ende: finished (keine weitere Übergabe)\n"


def test_same_input_gives_same_output_and_nothing_is_stored(
    flow_file, tmp_path
):
    before = sorted(p.name for p in tmp_path.iterdir())
    args = (str(flow_file), "summary", (("work", '{"report": "R"}'),))
    first = project_turn(*args)
    assert project_turn(*args).text == first.text
    assert sorted(p.name for p in tmp_path.iterdir()) == before


def test_invalid_answer_is_rejected(flow_file):
    with pytest.raises(AnswerError, match="kein Objekt"):
        project_turn(str(flow_file), "work", (("work", "[]"),))


def test_flow_without_ops_cannot_bind_package(flow_file):
    flow = load_flow_file(flow_file)
    with pytest.raises(FlowError, match="kein ops-Modul deklariert"):
        load_package_ops(type(flow)(**{**flow.__dict__, "ops": None}))
