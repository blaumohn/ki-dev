import json

import pytest
from typer.testing import CliRunner

from ki_dev.cli import app
from ki_dev.ops.context import beads_reader
from tests.step_cli_fixtures import (
    FULL,
    _command,
    _preflight_project,
)
from tests.step_cli_fixtures import (
    bd as bd,
)
from tests.step_cli_fixtures import (
    guideline_sources as guideline_sources,
)
from tests.turn_helpers import (
    WRITE_STATES,
    flow_step,
    handoff_of,
    write_done,
)

runner = CliRunner()


@pytest.mark.parametrize("step", WRITE_STATES)
def test_every_step_prints_plain_handoff(bd, step):
    result = handoff_of(step)
    assert result.exit_code == 0
    assert result.stdout.startswith(f"Schritt: {step}\n")
    assert "Bead: x-1 - Titel [red]rot[/red]\n" in result.stdout
    assert "\x1b" not in result.stdout
    assert "GEHEIME" not in result.stdout
    assert result.stderr == ""
    assert bd.calls == [["bd", "--readonly", "show", "x-1", "--json"]]


def test_same_input_gives_same_output(bd):
    # Nicht review: dessen Bericht trägt einen Zeitstempel, und ohne
    # eigenes Projekt liefe der Vorlauf dieses Repos (pytest) rekursiv.
    first = handoff_of("implement").stdout
    assert handoff_of("implement").stdout == first


def test_missing_bead_names_id_on_stderr(bd):
    bd.state.update(
        returncode=1,
        stdout=json.dumps(
            {"error": "no issues found matching the provided IDs"}
        ),
    )
    result = handoff_of('implement')
    assert result.exit_code == 1
    assert result.stdout == ""
    assert (
        result.stderr == "Beads-Lesefehler: Bead x-1 nicht gefunden\n"
    )


def test_long_lines_are_not_wrapped(bd):
    bd.state["stdout"] = json.dumps([FULL | {"title": "T" * 300}])
    result = handoff_of('implement', terminal_width=40)
    assert f"Bead: x-1 - {'T' * 300}\n" in result.stdout


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["x-1"],
        ["x-1", "unbekannt"],
        ["x-1", ""],
        ["", "map"],
        ["-x", "map"],
        ["x-1", "finished"],
        ["x-1", "map", "map"],
    ],
)
def test_incomplete_or_invalid_call_exits_2_without_bd(bd, args):
    result = flow_step("map", *args)
    assert result.exit_code == 2
    assert bd.calls == []


@pytest.mark.parametrize(
    "args",
    [
        ["step", "x-1"],
        ["step", "x-1", "--step", "implement"],
        ["step", "x-1", "--step", "review", "--next-turn"],
        ["step"],
    ],
)
def test_bead_form_without_flow_is_gone_without_alias(bd, args):
    result = runner.invoke(app, args)
    assert result.exit_code == 2
    assert bd.calls == []


def test_help_explains_the_call_and_shows_examples(bd):
    result = flow_step("map", "--help")
    assert result.exit_code == 0
    for text in (
        "BEAD_ID",
        "ZUSTAND",
        "ZUSTAND=DATEI",
        "ki-dev -f map step projekt-42 map.review",
        "map.review=review.json",
        "implement.preflight=vorlauf.json",
        "Herkunft",
        "Nichts wird gespeichert",
        "--preflight-skip",
        "höchstens",
        "feedback_max_chars",
        "docs/step.de.md",
    ):
        assert text in result.output
    assert "--step" not in result.output
    assert "--next-turn" not in result.output
    assert bd.calls == []


@pytest.mark.parametrize(
    "args",
    [
        ["handoff", "x-1", "--step", "implement"],
        ["handoff", "map", "--agent", "codex", "--session", "s"],
        ["handoff", "local"],
    ],
)
def test_former_handoff_command_is_gone_without_alias(bd, args):
    result = runner.invoke(app, args)
    assert result.exit_code == 2
    assert bd.calls == []


@pytest.mark.parametrize("step", ["map", "graph", "materialize"])
def test_missing_source_refs_block_only_reference_steps(bd, step):
    bead = {k: v for k, v in FULL.items() if k != "metadata"}
    bd.state["stdout"] = json.dumps([bead])
    result = handoff_of(step)
    assert result.exit_code == 2
    assert result.stdout == ""
    assert "metadata.handoff.source_refs" in result.stderr


def test_build_works_without_metadata(bd):
    bead = {k: v for k, v in FULL.items() if k != "metadata"}
    bd.state["stdout"] = json.dumps([bead])
    assert (
        handoff_of('implement').exit_code
        == 0
    )


def test_missing_contract_fields_are_named_on_stderr(bd):
    bead = FULL | {"design": "", "acceptance_criteria": 5}
    bd.state["stdout"] = json.dumps([bead])
    result = handoff_of('implement')
    assert result.exit_code == 2
    assert result.stdout == ""
    assert "acceptance_criteria" in result.stderr
    assert "design" in result.stderr


def test_markup_like_field_path_is_printed_literally(bd):
    bd.state["stdout"] = json.dumps(
        [FULL | {"metadata": {"handoff": {"source_refs": [3]}}}]
    )
    result = handoff_of('map')
    assert "metadata.handoff.source_refs[0]" in result.stderr


@pytest.mark.parametrize(
    "change",
    [
        {"stdout": "kein json"},
        {"stdout": json.dumps([FULL, FULL])},
        {"stdout": json.dumps([FULL | {"id": "andere"}])},
        {"returncode": 1},
        {"hang": True},
    ],
)
def test_adapter_errors_exit_1_without_raw_output(
    bd, change, monkeypatch
):
    monkeypatch.setattr(beads_reader, "BD_TIMEOUT_S", 0.5)
    bd.state.update(change)
    result = handoff_of('map')
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "Beads-Lesefehler" in result.stderr
    assert "GEHEIME" not in result.stderr
    assert "boese" not in result.stderr
    assert len(result.stderr) < 300


_OK_CHECK = f"[{_command('ok', 'print(1)')}]"


def test_productive_step_appends_selected_guidelines(
    bd, tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    result = handoff_of('materialize')
    assert result.exit_code == 0, result.stderr
    base, block = result.stdout.split("\nLEITLINIEN (mitgeliefert", 1)
    assert "Hinweis für den Menschen" in base
    for prefix in ("Q0", "Q1"):
        assert f"- {prefix}:materialize-task" in block
        assert f"- {prefix}:shared" in block
        assert block.count(f"- {prefix}:shared") == 1
        assert f"{prefix}:materialize-review" not in block
        assert f"{prefix}:implement-task" not in block
    assert (
        "--- docs/policies/technikleitlinie.de.yaml#common ---\n"
        "## Q1 common\n\n- Q1:common\n"
    ) in block


def test_source_review_appends_review_guidelines(
    bd, tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    result = write_done('graph')
    assert result.exit_code == 0, result.stderr
    assert "- Q0:graph-task" in result.stdout
    assert "- Q0:graph-review" in result.stdout
    assert ".local" not in {p.name for p in tmp_path.iterdir()}


def test_build_review_appends_guidelines_after_report(
    bd, tmp_path, monkeypatch
):
    _preflight_project(tmp_path, checks=_OK_CHECK)
    monkeypatch.chdir(tmp_path)
    result = write_done("implement")
    assert result.exit_code == 0, result.stderr
    text = result.stdout
    assert text.index("PRUEFBERICHT") < text.index("\nLEITLINIEN")
    assert "- Q0:implement-review" in text
    assert "- Q1:implement-task" in text


def test_missing_guideline_source_blocks_preflight(
    bd, tmp_path, monkeypatch
):
    _preflight_project(tmp_path, checks=_OK_CHECK)
    (tmp_path / "docs/policies/technikleitlinie.de.yaml").unlink()
    monkeypatch.chdir(tmp_path)
    result = write_done("implement")
    assert result.exit_code == 1
    assert result.stdout == ""
    assert result.stderr == (
        "Leitlinienquelle nicht lesbar: docs/policies/"
        "technikleitlinie.de.yaml: nicht lesbar (FileNotFoundError)\n"
    )
    assert not (tmp_path / ".local").exists()


@pytest.mark.parametrize(
    ("content", "problem"),
    [
        ("GEHEIM: [\n", "ungültiges YAML (Zeile 2, Spalte 1)"),
        ('{"title": "GEHEIM"}', "(Wurzel): Pflichtfeld"),
    ],
)
def test_invalid_guideline_source_exits_2_without_raw_text(
    bd, tmp_path, monkeypatch, content, problem
):
    _preflight_project(tmp_path, checks=_OK_CHECK)
    source = tmp_path / "docs/policies/programmierleitlinie.de.yaml"
    source.write_text(content)
    monkeypatch.chdir(tmp_path)
    result = write_done("implement")
    assert result.exit_code == 2
    assert result.stdout == ""
    assert result.stderr.startswith(
        "Leitlinienquelle ungültig: "
        "docs/policies/programmierleitlinie.de.yaml\n"
    )
    assert problem in result.stderr
    assert "GEHEIM" not in result.stderr
    assert not (tmp_path / ".local").exists()
