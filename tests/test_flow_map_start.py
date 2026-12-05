"""map, graph und materialize laufen über start und resume."""

import json
from dataclasses import replace
from pathlib import Path

import pytest
import typer
from typer.testing import CliRunner

from ki_dev.adapter.executors.container import ContainerProcess
from ki_dev.flow.model import load_flow
from ki_dev.flow_ops import load_ops
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.context.beads_reader import BeadsReadError
from ki_dev.ops.git.finalizer import StaticFinalizer
from ki_dev.runner import cli
from ki_dev.runner.beads import BeadsMount
from tests.handoff_fixtures import _preflight_project
from tests.test_agent_container import _worktree
from tests.test_investigate_flow import PASS, write_guidelines

FLOWS = ["map", "graph", "materialize"]


def _issue(source_refs):
    return BeadInput(
        id="x-1",
        title="Planung",
        description="Notizen",
        design="Kartieren",
        acceptance_criteria="1. Karte mit Fundstelle",
        source_refs=source_refs,
        model_tier="mittel",
    )


@pytest.fixture
def project(tmp_path, monkeypatch):
    work = tmp_path / "work"
    work.mkdir()
    # Gültige Prüfliste: materialize zeigt sie im Baustein
    # criteria_commands, eine leere Tabelle wäre ungültig.
    _preflight_project(
        work, checks='[{name="tests", argv=["true"], timeout_s=5}]',
    )
    write_guidelines(work)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "_finalizer", lambda _: StaticFinalizer())
    return work


def _profile(tmp_path, project) -> Path:
    path = tmp_path / "profile.toml"
    path.write_text(
        f"workdir = {json.dumps(str(project))}\n"
        'access_profile = "write"\n'
        '[worker]\nexecutor = "mock"\nanswers = ["{}"]\n'
        '[review]\nexecutor = "mock"\nanswers = '
        + json.dumps([json.dumps(PASS)])
        + "\n[finalization]\n"
        f"target_workdir = {json.dumps(str(project))}\n"
        'target_ref = "HEAD"\ncommit_message = "Planung"\n',
        encoding="utf-8",
    )
    return path


def _start(tmp_path, project, name):
    profile = (
        _materialize_profile(tmp_path, project, [PASS])
        if name == "materialize" else _profile(tmp_path, project)
    )
    return CliRunner().invoke(
        cli.commands(load_flow(name), tmp_path / "flow.toml"),
        [
            "start", "x-1",
            "--profile", str(profile),
            "--run-id", "planung",
            "--runs-dir", str(tmp_path / "runs"),
        ],
    )


@pytest.mark.parametrize("name", FLOWS)
def test_mock_run_finishes(tmp_path, project, monkeypatch, name):
    monkeypatch.setattr(
        cli, "read_issue", lambda *_: _issue(["notizen.md:1"])
    )
    result = _start(tmp_path, project, name)
    if result.exception:
        raise result.exception
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "finished"
    flow = load_flow(name)
    assert flow.ops == "ki_dev.runner.cli"


@pytest.mark.parametrize("name", FLOWS)
def test_write_role_binds_original_beads(tmp_path, name):
    main, worktree = _worktree(tmp_path)
    mounts = BeadsMount(worktree, tmp_path / "run")
    with mounts.scope():
        process = mounts.process(
            ContainerProcess(Path("launcher"), "agent:test"),
            load_flow(name), name
        )
        assert process.beads_source == main / ".beads"


@pytest.mark.parametrize("name", FLOWS)
def test_cli_offers_start_and_resume(name):
    flow = load_flow(name)
    command = typer.main.get_command(load_ops(flow, Path("flow.toml")))
    assert {"start", "resume"} <= set(command.commands)


def test_map_without_source_refs_stops_before_agent_call(
    tmp_path, project, monkeypatch
):
    monkeypatch.setattr(cli, "read_issue", lambda *_: _issue(None))
    result = _start(tmp_path, project, "map")
    document = json.loads(result.stdout)
    assert document["status"] == "stopped"
    assert "metadata.handoff.source_refs" in document["reason"]
    assert document["usage"]["calls"] == 0


FIX = {
    "event": "fix", "detail": "Kriterium schärfen",
    "requirement_ref": "AC1",
}
CORRECTED = "1. Karte mit Fundstelle und Zeile"
CORRECTED_TITLE = "Planung nach Korrektur"


def _materialize_profile(tmp_path, project, reviews) -> Path:
    path = _profile(tmp_path, project)
    source = path.read_text(encoding="utf-8")
    answers = json.dumps([json.dumps(item) for item in reviews])
    source = source.replace(
        'answers = ["{}"]', 'answers = ["{}", "{}", "{}"]'
    ).replace(
        "answers = " + json.dumps([json.dumps(PASS)]),
        f"answers = {answers}",
    )
    path.write_text(source, encoding="utf-8")
    return _add_cut_review(path)


def _add_cut_review(path: Path) -> Path:
    """Pflicht: materialize verlangt im Profil ``[cut_review]``. Erst
    nach dem Ersetzen der Antworten anhängen; die Rolle besteht."""
    with path.open("a", encoding="utf-8") as profile:
        profile.write(
            '[cut_review]\nexecutor = "mock"\nanswers = '
            + json.dumps([json.dumps(PASS)])
            + "\n"
        )
    return path


def _worker_turns(tmp_path) -> int:
    turns = tmp_path / "runs" / "planung" / "handoffs" / "turns"
    if not turns.is_dir():
        return 0
    return len(list(turns.glob("*-worker*.md")))


def _review_handoffs(tmp_path) -> list[str]:
    turns = tmp_path / "runs" / "planung" / "handoffs" / "turns"
    return [
        path.read_text(encoding="utf-8")
        for path in sorted(turns.glob("*-review*.md"))
    ]


def _written(tmp_path, *, complete=True):
    """Stand des Vorgangs je Lesezugriff: vor dem ersten Worker-Zug nur
    source_refs, danach vom Worker vervollständigt, nach dem
    Korrekturzug mit geändertem Kriterientext und Titel (die erneute
    Review-Übergabe von materialize zeigt vom Vorgang nur den Titel)."""
    def read(*_args):
        turns = _worker_turns(tmp_path)
        if turns == 0 or not complete:
            return BeadInput(
                id="x-1", title="Planung", description="Notizen",
                source_refs=["notizen.md:1"],
                model_tier="mittel",
            )
        if turns == 1:
            return _issue(["notizen.md:1"])
        return replace(
            _issue(["notizen.md:1"]),
            title=CORRECTED_TITLE, acceptance_criteria=CORRECTED,
        )
    return read


def _start_materialize(tmp_path, project, reviews):
    return CliRunner().invoke(
        cli.commands(load_flow("materialize"), tmp_path / "flow.toml"),
        [
            "start", "x-1",
            "--profile",
            str(_materialize_profile(tmp_path, project, reviews)),
            "--run-id", "planung",
            "--runs-dir", str(tmp_path / "runs"),
        ],
    )


def test_review_reads_issue_written_by_worker(
    tmp_path, project, monkeypatch
):
    monkeypatch.setattr(cli, "read_issue", _written(tmp_path))
    result = _start_materialize(tmp_path, project, [PASS])
    if result.exception:
        raise result.exception
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "finished"
    assert len(_review_handoffs(tmp_path)) == 1


def test_second_review_shows_corrected_issue(
    tmp_path, project, monkeypatch
):
    monkeypatch.setattr(cli, "read_issue", _written(tmp_path))
    result = _start_materialize(tmp_path, project, [FIX, PASS])
    if result.exception:
        raise result.exception
    assert json.loads(result.stdout)["status"] == "finished"
    first, second = _review_handoffs(tmp_path)
    assert CORRECTED_TITLE not in first
    assert f"Bead: x-1 - {CORRECTED_TITLE}" in second


def test_review_stops_when_worker_left_criteria_missing(
    tmp_path, project, monkeypatch
):
    monkeypatch.setattr(
        cli, "read_issue", _written(tmp_path, complete=False)
    )
    result = _start_materialize(tmp_path, project, [PASS])
    document = json.loads(result.stdout)
    assert result.exit_code == 2, result.output
    assert document["status"] == "stopped"
    assert "BeadInputInvalidError" in document["reason"]
    assert "acceptance_criteria" in document["reason"]
    assert _review_handoffs(tmp_path) == []


def test_read_error_reaches_caller_without_review_handoff(
    tmp_path, project, monkeypatch
):
    written = _written(tmp_path)

    def read(*args):
        if _worker_turns(tmp_path):
            raise BeadsReadError("bd show x-1 gescheitert")
        return written(*args)

    monkeypatch.setattr(cli, "read_issue", read)
    result = _start_materialize(tmp_path, project, [PASS])
    assert result.exit_code == 2, result.output
    assert "bd show x-1 gescheitert" in result.output
    assert _worker_turns(tmp_path) == 1
    assert _review_handoffs(tmp_path) == []


THREE = "1. Karte\n2. Fundstelle\n3. Zeile"
FOUR = THREE + "\n4. Spalte"


def _fix(ref):
    return {"event": "fix", "detail": "Kriterium schärfen",
            "requirement_ref": ref}


def _criteria_by_worker_turn(tmp_path, by_turn):
    """Vor dem ersten Worker-Zug ohne Kriterien, danach die Kriterien
    des letzten Worker-Zugs."""
    def read(*_args):
        turns = _worker_turns(tmp_path)
        criteria = by_turn[min(turns, len(by_turn) - 1)]
        return BeadInput(
            id="x-1", title="Planung", description="Notizen",
            design="Kartieren", acceptance_criteria=criteria,
            source_refs=["notizen.md:1"],
            model_tier="mittel",
        )
    return read


def _run_materialize(tmp_path, project, reviews, workers):
    path = _materialize_profile(tmp_path, project, reviews)
    source = path.read_text(encoding="utf-8").replace(
        'answers = ["{}", "{}", "{}"]',
        "answers = " + json.dumps(["{}"] * workers),
    ) + "[limits]\nmax_agent_calls = 8\n"  # zwei Phasen
    path.write_text(source, encoding="utf-8")
    result = CliRunner().invoke(
        cli.commands(load_flow("materialize"), tmp_path / "flow.toml"),
        [
            "start", "x-1", "--profile", str(path),
            "--run-id", "planung", "--runs-dir", str(tmp_path / "runs"),
        ],
    )
    if not isinstance(result.exception, (SystemExit, type(None))):
        raise result.exception
    return json.loads(result.stdout)


def test_fix_binds_to_criteria_written_by_worker(
    tmp_path, project, monkeypatch
):
    monkeypatch.setattr(cli, "read_issue", _criteria_by_worker_turn(
        tmp_path, [None, THREE],
    ))
    document = _run_materialize(
        tmp_path, project, [_fix("AC2"), PASS], workers=3,
    )
    assert document["status"] == "finished"
    assert _worker_turns(tmp_path) == 3
    assert len(_review_handoffs(tmp_path)) == 2


def test_fix_binds_to_criteria_added_in_correction(
    tmp_path, project, monkeypatch
):
    monkeypatch.setattr(cli, "read_issue", _criteria_by_worker_turn(
        tmp_path, [None, THREE, FOUR],
    ))
    document = _run_materialize(
        tmp_path, project, [_fix("AC2"), _fix("AC4"), PASS], workers=4,
    )
    assert document["status"] == "finished"
    assert _worker_turns(tmp_path) == 4
    assert len(_review_handoffs(tmp_path)) == 3


def test_fix_binds_to_rendered_issue_after_later_change(
    tmp_path, project, monkeypatch
):
    """Nach dem Rendern der ersten Review-Übergabe fallen AC2 und AC3
    weg; die Antwort mit Bezug AC2 gilt weiter dem gerenderten Stand."""
    written = _criteria_by_worker_turn(tmp_path, [None, THREE])

    def read(*args):
        if _review_handoffs(tmp_path):
            return replace(
                written(*args), acceptance_criteria="1. Karte"
            )
        return written(*args)

    monkeypatch.setattr(cli, "read_issue", read)
    document = _run_materialize(
        tmp_path, project, [_fix("AC2"), PASS], workers=3,
    )
    assert document["status"] == "finished"
    assert _worker_turns(tmp_path) == 3


def test_fix_on_missing_criterion_goes_to_decision(
    tmp_path, project, monkeypatch
):
    monkeypatch.setattr(cli, "read_issue", _criteria_by_worker_turn(
        tmp_path, [None, THREE],
    ))
    document = _run_materialize(
        tmp_path, project, [_fix("AC9"), PASS], workers=2,
    )
    assert document["state"] == "materialize.decision"
    assert _worker_turns(tmp_path) == 1


def _refs(monkeypatch, changed=("x-1",)):
    """Zähler-Ref als Beads-Stand; jedes Delta meldet ``changed``."""
    ref = {"n": 0}
    from ki_dev.deltas import ChangeMedium, VcsRef, step_delta
    from ki_dev.deltas.contract import BeadsDelta, BeadsIssueChange
    from ki_dev.runner import beads_base

    def capture(_repo):
        return VcsRef(ChangeMedium.BEADS, f"r{ref['n']}")

    def delta(_repo, boundary):
        return BeadsDelta(boundary, tuple(
            BeadsIssueChange(item, "modified") for item in changed
        ), "Geändert")

    monkeypatch.setattr(cli, "beads_store_exists", lambda _: True)
    for module in (step_delta, beads_base):
        monkeypatch.setattr(module, "capture_beads_ref", capture)
    monkeypatch.setattr(beads_base, "build_beads_delta", delta)
    return ref
