import json

import pytest

from ki_dev.ops.checks.preflight import PreflightConfigError
from ki_dev.ops.context.bead_input import BeadInputInvalidError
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
    write_done,
)


def test_review_preflight_success_runs_checks_and_appends_report(
    bd, tmp_path, monkeypatch, capsys,
):
    _preflight_project(
        tmp_path, checks=f"[{_command('ok', 'print(1)')}]"
    )
    monkeypatch.chdir(tmp_path)
    result = write_done("implement")
    assert result.exit_code == 0
    assert result.text.startswith("Schritt: review\n")
    assert "PRUEFBERICHT vorlauf-start=" in result.text
    assert "- ok: PASS" in result.text
    assert (
        capsys.readouterr().err == "Vorlauf: ok läuft (Timeout 5 s) …\n"
    )
    artifacts = list(
        (tmp_path / ".local" / "handoff" / "preflight").glob("*.json")
    )
    assert len(artifacts) == 1
    assert json.loads(artifacts[0].read_text())["valid"] is True


def test_review_preflight_check_failure_exits_1_with_repair_message(
    bd, tmp_path, monkeypatch, capsys,
):
    fail_code = "import sys; sys.exit(1)"
    _preflight_project(
        tmp_path, checks=f"[{_command('fails', fail_code)}]"
    )
    monkeypatch.chdir(tmp_path)
    result = write_done("implement")
    assert result.exit_code == 1
    assert result.text.startswith(
        "Empfänger: Umsetzer (Vorlauf fehlgeschlagen)"
    )
    assert "Vorlauf ohne Review-Übergabe" in result.text
    assert "fails: FAIL" in result.text
    assert ".local/handoff/preflight" in result.text
    assert capsys.readouterr().err.startswith("Vorlauf: fails läuft")


def test_review_preflight_repair_finding_names_artifact_file_once(
    bd, tmp_path, monkeypatch
):
    _preflight_project(
        tmp_path,
        checks=f"[{_command('fails', 'import sys; sys.exit(1)')}]",
    )
    monkeypatch.chdir(tmp_path)
    result = write_done("implement")
    (artifact,) = (tmp_path / ".local" / "handoff" / "preflight").glob(
        "*.json"
    )
    assert result.text.count("Vollständig:") == 1
    assert (
        f"Vollständig: .local/handoff/preflight/{artifact.name}"
        in result.text
    )


def test_review_preflight_correction_failure_stops_before_checks(
    bd, tmp_path, monkeypatch
):
    _preflight_project(
        tmp_path,
        corrections=(
            f"[{_command('bad-correction', 'import sys; sys.exit(3)')}]"
        ),
        checks=f"[{_command('never-runs', 'raise SystemExit(1)')}]",
    )
    monkeypatch.chdir(tmp_path)
    result = write_done("implement")
    assert result.exit_code == 1
    assert "bad-correction: FAIL" in result.text
    assert "never-runs: OMITTED" in result.text


def test_review_preflight_reports_passed_correction_after_check_fails(
    bd, tmp_path, monkeypatch
):
    """Eine erfolgreiche Korrektur kann den Arbeitsbaum bereits
    veraendert haben; der Reparaturbefund darf sie nicht ausblenden,
    nur weil ein spaeterer Check scheitert."""
    _preflight_project(
        tmp_path,
        corrections=f"[{_command('good-correction', 'print(1)')}]",
        checks=(f"[{_command('fails', 'import sys; sys.exit(1)')}]"),
    )
    monkeypatch.chdir(tmp_path)
    result = write_done("implement")
    assert result.exit_code == 1
    assert "good-correction: PASS" in result.text
    assert "fails: FAIL" in result.text


def test_review_preflight_repair_hint_covers_fail_not_only_pass(
    bd, tmp_path, monkeypatch
):
    """Auch ein fehlgeschlagener Befehl kann den Arbeitsbaum bereits
    veraendert haben (z. B. ein Formatter, der eine Datei aendert und
    danach scheitert); der Hinweis darf nicht nur PASS erwaehnen."""
    _preflight_project(
        tmp_path,
        checks=f"[{_command('fails', 'import sys; sys.exit(1)')}]",
    )
    monkeypatch.chdir(tmp_path)
    result = write_done("implement")
    assert result.exit_code == 1
    assert "PASS wie" in result.text
    assert "FAIL" in result.text


def test_review_preflight_without_git_repository_succeeds(
    bd, tmp_path, monkeypatch, capsys,
):
    """Der Vorlauf bindet den Bericht nicht mehr an einen Quellstand
    und braucht deshalb kein Git-Repository am cwd."""
    (tmp_path / "pyproject.toml").write_text(
        "[tool.ki-dev.handoff.preflight]\n"
        "corrections = []\n"
        f"checks = [{_command('ok', 'print(1)')}]\n"
    )
    monkeypatch.chdir(tmp_path)
    result = write_done("implement")
    assert result.exit_code == 0
    assert "PRUEFBERICHT vorlauf-start=" in result.text
    assert (
        capsys.readouterr().err == "Vorlauf: ok läuft (Timeout 5 s) …\n"
    )


def test_review_preflight_artifact_failure_is_reported(
    bd, tmp_path, monkeypatch
):
    """Ein Artefaktfehler ausserhalb eines einzelnen Befehls muss ein
    kurzer Reparaturbefund mit Exit 1 sein, kein unbehandelter
    Traceback."""
    _preflight_project(
        tmp_path, checks=f"[{_command('ok', 'print(1)')}]"
    )
    blocker = tmp_path / ".local" / "handoff" / "preflight"
    blocker.parent.mkdir(parents=True, exist_ok=True)
    blocker.write_text("kein Verzeichnis")
    monkeypatch.chdir(tmp_path)
    result = write_done("implement")
    assert result.exit_code == 1
    assert result.text.startswith(
        "Empfänger: Umsetzer (Vorlauf fehlgeschlagen)"
    )
    assert "Vorlauf-Ausführungsfehler" in result.text


def test_review_without_preflight_config_is_rejected(
    bd, tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(PreflightConfigError):
        write_done("implement")


@pytest.mark.parametrize("target", ["map", "graph"])
def test_review_of_source_target_needs_only_refs(bd, target):
    bead = {
        k: v
        for k, v in FULL.items()
        if k not in ("design", "acceptance_criteria")
    }
    bd.state["stdout"] = json.dumps([bead])
    result = write_done(target)
    assert result.exit_code == 0
    assert result.text.startswith("Schritt: review\n")
    assert f"Reviewziel: {target}\n" in result.text
    assert "PRUEFBERICHT" not in result.text


@pytest.mark.parametrize("target", ["map", "graph", "materialize"])
def test_review_of_source_target_runs_no_preflight_or_process(
    bd, tmp_path, monkeypatch, target
):
    """Quellen-/Materialisierungsreviews laufen ohne pyproject.toml
    und ohne Prozessaufrufe (AC4: kein Code-Pruefvorlauf)."""
    monkeypatch.chdir(tmp_path)
    result = write_done(target)
    assert result.exit_code == 0
    assert "PRUEFBERICHT" not in result.text
    preflight_dir = tmp_path / ".local" / "handoff" / "preflight"
    assert not preflight_dir.exists()


@pytest.mark.parametrize("target", ["map", "graph", "materialize"])
def test_review_of_source_target_ignores_failing_preflight(
    bd, tmp_path, monkeypatch, target
):
    """AC4: Nur build fuehrt den Code-Pruefvorlauf aus. Ein konfigu-
    rierter, hier absichtlich fehlschlagender Check darf ein Quellen-/
    Materialisierungsreview nicht beeinflussen: Es startet ihn gar
    nicht erst."""
    fail_code = "import sys; sys.exit(1)"
    _preflight_project(
        tmp_path, checks=f"[{_command('fails', fail_code)}]"
    )
    monkeypatch.chdir(tmp_path)
    result = write_done(target)
    assert result.exit_code == 0
    assert "PRUEFBERICHT" not in result.text
    preflight_dir = tmp_path / ".local" / "handoff" / "preflight"
    assert not preflight_dir.exists()


def test_review_of_materialize_needs_refs_and_contract(bd):
    bead = {k: v for k, v in FULL.items() if k != "metadata"}
    bd.state["stdout"] = json.dumps([bead])
    with pytest.raises(BeadInputInvalidError) as caught:
        write_done("materialize")
    assert "metadata.handoff.source_refs" in caught.value.problems


def test_review_validates_bead_before_preflight_config(
    bd, tmp_path, monkeypatch
):
    """Kein pyproject.toml am cwd noetig, wenn der Bead bereits formal
    unvollstaendig ist: Bead-Validierung geht der Konfiguration vor."""
    bd.state["stdout"] = json.dumps(
        [{k: v for k, v in FULL.items() if k != "design"}]
    )
    monkeypatch.chdir(tmp_path)
    with pytest.raises(BeadInputInvalidError) as caught:
        write_done("implement")
    assert "design" in caught.value.problems


