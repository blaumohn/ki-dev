"""Leitlinien beider Rollen über ``-f implement`` und PackageRunner.

Die Mock-Executoren zeichnen vollständige Übergaben auf. Goldens
lassen sich wie die step-Goldens mit UPDATE_GOLDEN=1 erneuern.
"""

import json
import os
from pathlib import Path

import pytest
from typer import Exit

from ki_dev.cli import main
from ki_dev.flow.model import load_flow
from ki_dev.handoff.boundary import guideline_choice
from ki_dev.ops.checks import preflight_output
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.context.blocks import state_turn
from ki_dev.ops.context.guidelines import (
    render_guideline_block,
    select_guidelines,
)
from ki_dev.ops.context.guidelines_source import load_guidelines
from ki_dev.runner.turns import declared_turns
from tests.guideline_fixtures import (
    SOURCES,
    guideline_data,
    write_guidelines,
)
from tests.test_handoff_golden import _normalized
from tests.test_runner_cli_package import (
    profile,
    writing_mock,
)
from tests.test_runner_cli_package import (
    project as project_fixture,
)

REPO = Path(__file__).resolve().parents[1]
GOLDEN = Path(__file__).parent / "golden" / "runner"
# Gemessene Fixture-Blöcke: worker 1043, review 1377; + 10 %.
FIXTURE_BLOCK_MAX_CHARS = {"worker": 1148, "review": 1515}
# Repo-Blöcke: implement.write 28949, implement.review 28949;
# jeweils + 10 %, aufgerundet. Grenzen gehören nur ins Testnetz.
BLOCK_MAX_CHARS = {"worker": 31844, "review": 31844}


@pytest.fixture
def project(tmp_path, monkeypatch):
    return project_fixture.__wrapped__(tmp_path, monkeypatch)


def _start(tmp_path, path, capsys):
    with pytest.raises(SystemExit) as caught:
        main([
            "-f", "implement", "start", "x-1",
            "--profile", str(path), "--run-id", "r7",
            "--runs-dir", str(tmp_path / "runs"),
        ])
    captured = capsys.readouterr()
    return caught.value.code, captured.out, captured.err


def test_role_handoffs_match_goldens(
    tmp_path, project, monkeypatch, capsys,
):
    # Die argv-Kürzung darf den Python-Pfad nicht vorzeitig kürzen.
    monkeypatch.setattr(
        preflight_output, "_MAX_ARGV_DISPLAY_CHARS", 10_000
    )
    calls = writing_mock(monkeypatch)
    path = profile(tmp_path, project)
    path.write_text(path.read_text().replace(
        "answers = ['{}', '{}']",
        "answers = ['{\"feedback\": \"Test bestanden\"}', '{}']",
    ))
    code, out, err = _start(
        tmp_path, path, capsys
    )
    assert code == 0, out + err
    assert json.loads(out)["status"] == "finished"
    assert len(calls) == 2
    for role, request in zip(("worker", "review"), calls, strict=True):
        actual = _normalized(request.prompt, tmp_path)
        block = _block(actual)
        assert len(block) < FIXTURE_BLOCK_MAX_CHARS[role]
        for index, source in enumerate(SOURCES):
            ids = ["common", "shared", "implement-task"]
            if role == "review":
                ids.append("implement-review")
            for section in ids:
                assert f"--- {source.path}#{section} ---" in block
                assert f"- Q{index}:{section}" in block
            if role == "worker":
                assert f"- Q{index}:implement-review" not in block
        path = GOLDEN / f"implement-{role}.txt"
        if os.environ.get("UPDATE_GOLDEN") == "1":
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(actual, encoding="utf-8")
        assert actual == path.read_text(encoding="utf-8")


def test_implement_handoff_lists_round_and_final_profile_checks(
    tmp_path, project, monkeypatch, capsys,
):
    calls = writing_mock(monkeypatch)
    path = profile(tmp_path, project)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(
            '\n[[tests]]\nname = "suite"\nargv = ["true"]\n'
            'stage = "final"\ntimeout_s = 2400\n'
        )

    code, out, err = _start(tmp_path, path, capsys)

    assert code == 0, out + err
    assert json.loads(out)["status"] == "finished"
    prompt = calls[0].prompt
    assert "aus `[[tests]]` im Profil:" in prompt
    assert "- profile-unit:" in prompt and "-c 'print(2)'" in prompt
    assert "[round (je Runde), Zeitgrenze 360.0 s]" in prompt
    assert (
        "- suite: true [final (Schlussvorlauf), Zeitgrenze 2400 s]"
        in prompt
    )
    assert "print(1)" not in prompt
    assert (
        "Prüfungen außerhalb der Liste gehören nicht zu diesem Lauf"
        in prompt
    )
    text = " ".join(prompt.split())
    assert (
        "Führe selbst keine Prüfung aus, die die Liste unten als final "
        "(Schlussvorlauf) markiert; ki-dev führt sie dort aus. "
        "Gezielte Tests zu den Kriterien führst du selbst aus."
        in text
    )
    assert (
        "Du musst sie nicht innerhalb der Zeitgrenze eines eigenen "
        "Werkzeugs nachstellen"
        not in text
    )


def test_repository_blocks_match_step_selection_within_limits(
    tmp_path, project, monkeypatch, capsys,
):
    repo = Path(__file__).resolve().parents[1]
    for source in SOURCES:
        (project / source.path).write_bytes(
            (repo / source.path).read_bytes()
        )
    documents = tuple(
        document for document in load_guidelines(repo)
        if document.source in SOURCES
    )
    calls = writing_mock(monkeypatch)
    code, out, err = _start(
        tmp_path, profile(tmp_path, project), capsys
    )
    assert code == 0, out + err
    assert json.loads(out)["status"] == "finished"
    assert len(calls) == 2
    for role, key, request in zip(
        ("worker", "review"),
        ("implement.write", "implement.review"),
        calls, strict=True,
    ):
        block = _block(request.prompt)
        assert block == render_guideline_block(
            select_guidelines(documents, key)
        )
        assert len(block) < BLOCK_MAX_CHARS[role]


def _edit_sources(project, edit):
    for source in SOURCES:
        path = project / source.path
        data = json.loads(path.read_text())
        data["common"] = []
        edit(data)
        path.write_text(json.dumps(data), encoding="utf-8")


@pytest.mark.parametrize("role", ["write", "review"])
def test_empty_declared_guidelines_fail_before_agent(
    tmp_path, project, monkeypatch, role, capsys,
):
    def empty(data):
        data["roles"][f"implement.{role}"]["sections"] = []

    _edit_sources(project, empty)
    calls = writing_mock(monkeypatch)
    code, out, err = _start(
        tmp_path, profile(tmp_path, project), capsys
    )
    assert code == 0, out + err
    document = json.loads(out)
    assert document["status"] == "stopped"
    state = "implement" if role == "write" else "implement.review"
    assert document["state"] == state
    assert document["reason"] == (
        f"FlowError: Übergabe in {state}: "
        "Baustein guidelines ohne Inhalt"
    )
    expected_calls = 0 if role == "write" else 1
    assert len(calls) == expected_calls


@pytest.mark.parametrize("role", ["write", "review"])
def test_missing_guideline_entry_fails_at_start_before_agent(
    tmp_path, project, monkeypatch, role, capsys,
):
    _edit_sources(
        project, lambda data: data["roles"].pop(f"implement.{role}")
    )
    calls = writing_mock(monkeypatch)
    code, out, err = _start(
        tmp_path, profile(tmp_path, project), capsys
    )
    assert code == 2, out + err
    assert "Leitlinienquelle ungültig" in err
    assert str(SOURCES[0].path) in err
    assert f"roles.implement.{role}: Eintrag fehlt" in err
    assert calls == []


def _block(prompt):
    start = prompt.index("\nLEITLINIEN (mitgeliefert;")
    return prompt[start:].split("\nVersuch:", 1)[0] + "\n"


def _write_sources(root, edit):
    """Fixture-Quellen schreiben; ``edit(index, data)`` ändert sie."""
    write_guidelines(root)
    for index, source in enumerate(SOURCES):
        data = guideline_data(f"Q{index}")
        edit(index, data)
        (root / source.path).write_text(json.dumps(data))


def _without_review(index, data):
    del data["roles"]["implement.review"]
    data["sections"][0]["text"] = "GEHEIMER REGELTEXT"


@pytest.mark.parametrize("only", [None, 1])
def test_missing_entry_at_the_guideline_boundary(
    tmp_path, monkeypatch, capsys, only
):
    _write_sources(
        tmp_path,
        lambda index, data: (
            _without_review(index, data)
            if only in (None, index) else None
        ),
    )
    monkeypatch.chdir(tmp_path)
    with pytest.raises(Exit) as caught:
        guideline_choice(load_flow("implement"), BeadInput())
    assert caught.value.exit_code == 2
    err = capsys.readouterr().err
    broken = SOURCES[0 if only is None else only]
    assert str(broken.path) in err
    assert "roles.implement.review: Eintrag fehlt" in err
    assert "roles.implement.write" not in err
    assert "GEHEIMER" not in err


def test_explicitly_empty_entry_counts_as_present(
    tmp_path, monkeypatch
):
    def empty(index, data):
        data["roles"]["implement.review"] = {
            "common": [], "sections": [],
        }

    _write_sources(tmp_path, empty)
    monkeypatch.chdir(tmp_path)
    choose = guideline_choice(load_flow("implement"), BeadInput())
    turn = state_turn(load_flow("implement"), "implement.review")
    assert choose(turn, BeadInput()) == ()


def test_turn_without_guidelines_needs_no_entry(tmp_path, monkeypatch):
    flow = load_flow("implement")
    guided = {
        turn.key for turn in declared_turns(flow)
        if "guidelines" in turn.context
    }
    unguided = {
        turn.key for turn in declared_turns(flow)
        if turn.key and "guidelines" not in turn.context
    }
    assert unguided and not unguided & guided

    def drop(index, data):
        for key in unguided:
            data["roles"].pop(key, None)

    _write_sources(tmp_path, drop)
    monkeypatch.chdir(tmp_path)
    guideline_choice(flow, BeadInput())


def test_no_sources_keeps_the_empty_block(tmp_path, monkeypatch):
    config = tmp_path / ".ki-dev/config.toml"
    config.parent.mkdir(parents=True)
    config.write_text("[guidelines]\nsources = []\n")
    monkeypatch.chdir(tmp_path)
    flow = load_flow("implement")
    choose = guideline_choice(flow, BeadInput())
    chosen = choose(state_turn(flow, "implement.review"), BeadInput())
    assert chosen == ()
    assert render_guideline_block(chosen).strip() == (
        "LEITLINIEN: keine (Repo deklariert keine Quellen)"
    )


FLOWS = sorted(
    p.stem for p in (REPO / "src/ki_dev/flow").glob("*.toml")
)


@pytest.mark.parametrize("name", FLOWS)
def test_shipped_flows_load_with_repository_guidelines(
    name, monkeypatch
):
    monkeypatch.chdir(REPO)
    guideline_choice(load_flow(name), BeadInput())
