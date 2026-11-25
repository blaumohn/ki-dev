"""Leitlinien beider Rollen über ``-f implement`` und PackageRunner.

Die Mock-Executoren zeichnen vollständige Übergaben auf. Goldens
lassen sich wie die step-Goldens mit UPDATE_GOLDEN=1 erneuern.
"""

import json
import os
from pathlib import Path

import pytest

from ki_dev.cli import main
from ki_dev.ops.checks import preflight_output
from ki_dev.ops.context.guidelines import (
    render_guideline_block,
    select_guidelines,
)
from ki_dev.ops.context.guidelines_source import load_guidelines
from tests.guideline_fixtures import SOURCES
from tests.test_handoff_golden import _normalized
from tests.test_runner_cli_package import (
    profile,
    writing_mock,
)
from tests.test_runner_cli_package import (
    project as project_fixture,
)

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
    assert (
        "Befehle der Stufe final führt ki-dev erst im Schlussvorlauf "
        "aus"
        in prompt
    )


def test_repository_blocks_match_step_selection_within_limits(
    tmp_path, project, monkeypatch, capsys,
):
    repo = Path(__file__).resolve().parents[1]
    for source in SOURCES:
        (project / source.path).write_bytes(
            (repo / source.path).read_bytes()
        )
    documents = load_guidelines(repo)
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


@pytest.mark.parametrize("role", ["write", "review"])
@pytest.mark.parametrize("missing", [False, True])
def test_empty_declared_guidelines_fail_before_agent(
    tmp_path, project, monkeypatch, missing, role, capsys,
):
    for source in SOURCES:
        path = project / source.path
        data = json.loads(path.read_text())
        data["common"] = []
        if missing:
            del data["roles"][f"implement.{role}"]
        else:
            data["roles"][f"implement.{role}"]["sections"] = []
        path.write_text(json.dumps(data), encoding="utf-8")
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


def _block(prompt):
    start = prompt.index("\nLEITLINIEN (mitgeliefert;")
    return prompt[start:].split("\nVersuch:", 1)[0] + "\n"
