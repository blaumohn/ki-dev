import json

import pytest
from typer import Exit
from typer.testing import CliRunner

from ki_dev.cli import app
from ki_dev.ops.context import beads_reader
from ki_dev.ops.context.bead_input import BeadInputInvalidError
from ki_dev.ops.context.beads_reader import BeadsReadError
from tests.handoff_fixtures import (
    FULL,
    _command,
    _preflight_project,
    write_smoke_preflight,
)
from tests.handoff_fixtures import (
    bd as bd,
)
from tests.handoff_fixtures import (
    guideline_sources as guideline_sources,
)
from tests.turn_helpers import (
    WRITE_STATES,
    handoff_of,
    write_done,
)

runner = CliRunner()


@pytest.mark.parametrize("step", WRITE_STATES)
def test_every_step_prints_plain_handoff(bd, step, tmp_path):
    write_smoke_preflight(tmp_path)
    result = handoff_of(step)
    assert result.exit_code == 0
    assert result.text.startswith(f"Schritt: {step}\n")
    assert "Bead: x-1 - Titel [red]rot[/red]\n" in result.text
    assert "\x1b" not in result.text
    assert "GEHEIME" not in result.text
    # Einmal vor Call (require_valid), einmal je gerenderter Übergabe;
    # Abläufe mit dem Baustein source_refs lesen dazu die bd:-Quelle.
    show = ["bd", "--readonly", "show", "x-1", "--json"]
    source = ["bd", "--readonly", "show", "x-k", "--json"]
    with_refs = {"map", "graph", "materialize"}
    sources = [source] if step in with_refs else []
    assert bd.calls == [show, show, *sources]


def test_same_input_gives_same_output(bd, tmp_path):
    # Nicht review: dessen Bericht trägt einen Zeitstempel, und ohne
    # eigenes Projekt liefe der Vorlauf dieses Repos (pytest) rekursiv.
    write_smoke_preflight(tmp_path)
    first = handoff_of("implement")
    assert handoff_of("implement") == first


def test_missing_bead_names_id(bd):
    bd.state.update(
        returncode=1,
        stdout=json.dumps(
            {"error": "no issues found matching the provided IDs"}
        ),
    )
    with pytest.raises(BeadsReadError, match="Bead x-1 nicht gefunden"):
        handoff_of("implement")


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
    with pytest.raises(BeadInputInvalidError) as caught:
        handoff_of(step)
    assert "metadata.handoff.source_refs" in caught.value.problems


def test_build_works_without_metadata(bd, tmp_path):
    bead = {k: v for k, v in FULL.items() if k != "metadata"}
    bd.state["stdout"] = json.dumps([bead])
    write_smoke_preflight(tmp_path)
    assert (
        handoff_of('implement').exit_code
        == 0
    )


def test_missing_contract_fields_are_named(bd):
    bead = FULL | {"design": "", "acceptance_criteria": 5}
    bd.state["stdout"] = json.dumps([bead])
    with pytest.raises(BeadInputInvalidError) as caught:
        handoff_of("implement")
    assert {"acceptance_criteria", "design"} <= set(
        caught.value.problems
    )


def test_markup_like_field_path_is_printed_literally(bd):
    bd.state["stdout"] = json.dumps(
        [FULL | {"metadata": {"handoff": {"source_refs": [3]}}}]
    )
    with pytest.raises(BeadInputInvalidError) as caught:
        handoff_of("map")
    assert "metadata.handoff.source_refs[0]" in str(caught.value)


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
def test_adapter_errors_hide_raw_output(
    bd, change, monkeypatch
):
    monkeypatch.setattr(beads_reader, "BD_TIMEOUT_S", 0.5)
    bd.state.update(change)
    with pytest.raises(BeadsReadError) as caught:
        handoff_of("map")
    diagnosis = str(caught.value)
    assert "GEHEIME" not in diagnosis
    assert "boese" not in diagnosis
    assert len(diagnosis) < 300


_OK_CHECK = f"[{_command('ok', 'print(1)')}]"


def test_productive_step_appends_selected_guidelines(
    bd, tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    result = handoff_of('materialize')
    assert result.exit_code == 0, result.text
    base, block = result.text.split("\nLEITLINIEN (mitgeliefert", 1)
    assert "Hinweis für den Menschen" in base
    for prefix in ("Q0", "Q1"):
        assert f"- {prefix}:materialize-task" in block
        assert f"- {prefix}:shared" in block
        assert block.count(f"- {prefix}:shared") == 1
        assert f"{prefix}:materialize-review" not in block
        assert f"{prefix}:implement-task" not in block
    assert (
        "--- .ki-dev/leitlinien/technikleitlinie.de.yaml#common ---\n"
        "## Q1 common\n\n- Q1:common\n"
    ) in block


def test_source_review_appends_review_guidelines(
    bd, tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    result = write_done('graph')
    assert result.exit_code == 0, result.text
    assert "- Q0:graph-task" in result.text
    assert "- Q0:graph-review" in result.text
    assert ".local" not in {p.name for p in tmp_path.iterdir()}


def test_build_review_appends_guidelines_after_report(
    bd, tmp_path, monkeypatch
):
    _preflight_project(tmp_path, checks=_OK_CHECK)
    monkeypatch.chdir(tmp_path)
    result = write_done("implement")
    assert result.exit_code == 0, result.text
    text = result.text
    assert text.index("PRUEFBERICHT") < text.index("\nLEITLINIEN")
    assert "- Q0:implement-review" in text
    assert "- Q1:implement-task" in text


def test_missing_guideline_source_blocks_preflight(
    bd, tmp_path, monkeypatch, capsys,
):
    _preflight_project(tmp_path, checks=_OK_CHECK)
    (tmp_path / ".ki-dev/leitlinien/technikleitlinie.de.yaml").unlink()
    monkeypatch.chdir(tmp_path)
    with pytest.raises(Exit) as caught:
        write_done("implement")
    assert caught.value.exit_code == 1
    out, err = capsys.readouterr()
    assert out == ""
    assert err == (
        "Leitlinienquelle nicht lesbar: .ki-dev/leitlinien/"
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
    bd, tmp_path, monkeypatch, capsys, content, problem
):
    _preflight_project(tmp_path, checks=_OK_CHECK)
    source = (
        tmp_path / ".ki-dev/leitlinien/programmierleitlinie.de.yaml"
    )
    source.write_text(content)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(Exit) as caught:
        write_done("implement")
    assert caught.value.exit_code == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith(
        "Leitlinienquelle ungültig: "
        ".ki-dev/leitlinien/programmierleitlinie.de.yaml\n"
    )
    assert problem in err
    assert "GEHEIM" not in err
    assert not (tmp_path / ".local").exists()
