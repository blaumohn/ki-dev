"""Repo-Quellenvertrag und sichtbare Fehler vor Agentenaufrufen."""

from dataclasses import replace
from pathlib import PurePosixPath

import pytest
from typer.testing import CliRunner

from ki_dev.cli import app
from ki_dev.flow.model import load_flow
from ki_dev.ops.context.guideline_config import (
    GuidelineConfigError,
    guideline_sources_from,
    load_guideline_sources,
)
from ki_dev.ops.context.guidelines_source import load_guidelines
from ki_dev.runner.turns import declared_turns
from ki_dev.step.boundary import guideline_choice
from tests.test_runner_cli_package import profile, writing_mock
from tests.test_runner_guidelines_golden import _start, project
from tests.turn_helpers import handoff_of

__all__ = ["project"]
NOTICE = "LEITLINIEN: keine (Repo deklariert keine Quellen)"


def _config(root, text):
    path = root / ".ki-dev/config.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_configured_order_and_arbitrary_paths(tmp_path):
    _config(tmp_path, '''
[other]
enabled = true
[guidelines]
sources = [
  { yaml = "custom/b.yaml", document = "pages/b.md" },
  { yaml = "a.yaml", document = "a.md" },
]
''')
    sources = load_guideline_sources(tmp_path)
    assert [source.path for source in sources] == [
        PurePosixPath("custom/b.yaml"), PurePosixPath("a.yaml"),
    ]
    assert sources[0].document == PurePosixPath("pages/b.md")


@pytest.mark.parametrize(("document", "field"), [
    ({}, "guidelines"),
    ({"guidelines": None}, "guidelines"),
    ({"guidelines": {}}, "guidelines.sources"),
    ({"guidelines": {"sources": None}}, "guidelines.sources"),
    ({"guidelines": {"sources": "SECRET"}}, "guidelines.sources"),
    ({"guidelines": {"sources": [7]}}, "guidelines.sources[0]"),
    ({"guidelines": {"sources": [{}]}}, "guidelines.sources[0].yaml"),
    ({"guidelines": {"sources": [{"yaml": "q"}]}},
     "guidelines.sources[0].document"),
    ({"guidelines": {"sources": [{"yaml": " ", "document": "x"}]}},
     "guidelines.sources[0].yaml"),
    ({"guidelines": {"sources": [{"yaml": "x", "document": 7}]}},
     "guidelines.sources[0].document"),
    ({"guidelines": {"sources": [], "SECRET": True}}, "guidelines"),
])
def test_memory_values_are_validated_without_raw_values(
    document, field,
):
    with pytest.raises(GuidelineConfigError) as caught:
        guideline_sources_from(document)
    message = str(caught.value)
    assert ".ki-dev/config.toml" in message
    assert field in message
    assert "SECRET" not in message


@pytest.mark.parametrize("raw", [b"[SECRET", b"\xff"])
def test_parse_errors_are_sanitized(tmp_path, raw):
    path = _config(tmp_path, "")
    path.write_bytes(raw)
    with pytest.raises(GuidelineConfigError) as caught:
        load_guideline_sources(tmp_path)
    assert ".ki-dev/config.toml" in str(caught.value)
    assert "SECRET" not in str(caught.value)


@pytest.mark.parametrize("text", [None, "[other]\nx = 1\n"])
def test_step_missing_config_exits_1(tmp_path, monkeypatch, text):
    if text is not None:
        _config(tmp_path, text)
    monkeypatch.chdir(tmp_path)
    result = handoff_of("implement")
    assert result.exit_code == 1
    assert ".ki-dev/config.toml" in result.output
    assert "[guidelines]\nsources = []" in result.output


@pytest.mark.parametrize("text", [None, "[other]\nx = 1\n"])
def test_runner_missing_config_prevents_agent(
    tmp_path, project, monkeypatch, capsys, text,
):
    path = project / ".ki-dev/config.toml"
    if text is None:
        path.unlink()
    else:
        path.write_text(text)
    calls = writing_mock(monkeypatch)
    code, out, err = _start(
        tmp_path, profile(tmp_path, project), capsys,
    )
    assert code == 1, out + err
    assert ".ki-dev/config.toml" in err
    assert "[guidelines]\nsources = []" in err
    assert calls == []


def test_empty_sources_are_explicit_in_both_runner_roles(
    tmp_path, project, monkeypatch, capsys,
):
    _config(project, "[guidelines]\nsources = []\n")
    calls = writing_mock(monkeypatch)
    code, out, err = _start(
        tmp_path, profile(tmp_path, project), capsys,
    )
    assert code == 0, out + err
    assert len(calls) == 2
    for request in calls:
        assert NOTICE in request.prompt
        assert "docs/policies" not in request.prompt


def test_empty_sources_in_local_handoff(tmp_path, monkeypatch):
    _config(tmp_path, "[guidelines]\nsources = []\n")
    monkeypatch.chdir(tmp_path)
    assert load_guidelines(tmp_path) == ()
    result = CliRunner().invoke(app, ["step", "local"])
    assert result.exit_code == 0, result.output
    assert NOTICE in result.stdout


def test_without_guideline_block_does_not_read_config(
    tmp_path, monkeypatch,
):
    flow = load_flow("implement")
    states = {
        name: replace(state, operations=tuple(
            replace(op, context=tuple(
                item for item in op.context if item != "guidelines"
            )) for op in state.operations
        )) for name, state in flow.states.items()
    }
    transitions = tuple(replace(
        edge, turn=replace(edge.turn, context=tuple(
            item for item in edge.turn.context if item != "guidelines"
        )) if edge.turn else None,
    ) for edge in flow.transitions)
    flow = replace(flow, states=states, transitions=transitions)
    assert all("guidelines" not in turn.context
               for turn in declared_turns(flow))
    monkeypatch.chdir(tmp_path)
    choice = guideline_choice(flow)
    assert not (tmp_path / ".ki-dev/config.toml").exists()
    assert all(choice(turn) == () for turn in declared_turns(flow))
