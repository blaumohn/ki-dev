from pathlib import Path

import pytest
from typer.testing import CliRunner

from ki_dev.cli import app
from tests.step_cli_fixtures import (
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
    handoff_of,
    write_done,
)

runner = CliRunner()


_NEEDS_SKIP = (
    "import sys; sys.exit(0 if sys.argv[1:] == ['--skip'] else 1)"
)


def _preflight_artifacts(tmp_path: Path) -> list[Path]:
    directory = tmp_path / ".local" / "handoff" / "preflight"
    return list(directory.glob("*"))


def test_review_preflight_args_are_appended_and_marked(
    bd, tmp_path, monkeypatch
):
    _preflight_project(
        tmp_path, checks=f"[{_command('tests', _NEEDS_SKIP)}]"
    )
    monkeypatch.chdir(tmp_path)
    result = write_done("implement", '--preflight-args', 'tests=--skip')
    assert result.exit_code == 0, result.stderr
    assert "- tests: PASS" in result.stdout
    assert "[ergänzt per --preflight-args]" in result.stdout


def test_review_without_preflight_args_still_fails_the_same_check(
    bd, tmp_path, monkeypatch
):
    _preflight_project(
        tmp_path, checks=f"[{_command('tests', _NEEDS_SKIP)}]"
    )
    monkeypatch.chdir(tmp_path)
    result = write_done("implement")
    assert result.exit_code == 1


@pytest.mark.parametrize(
    "value", ["tset=--skip", "tests", "tests=", "tests=-k 'offen"]
)
def test_review_invalid_preflight_args_exit_2_before_any_write(
    bd, tmp_path, monkeypatch, value
):
    _preflight_project(
        tmp_path, checks=f"[{_command('tests', 'pass')}]"
    )
    monkeypatch.chdir(tmp_path)
    result = write_done("implement", '--preflight-args', value)
    assert result.exit_code == 2
    assert result.stdout == ""
    assert result.stderr.startswith("Aufruf ungültig: --preflight-args")
    assert "Vorlauf:" not in result.stderr
    assert _preflight_artifacts(tmp_path) == []


@pytest.mark.parametrize(
    "state", ["map", "map.review", "materialize.review"]
)
def test_preflight_args_outside_a_preflight_flow_is_call_error(
    bd, tmp_path, monkeypatch, state
):
    _preflight_project(
        tmp_path, checks=f"[{_command('tests', 'pass')}]"
    )
    monkeypatch.chdir(tmp_path)
    result = handoff_of(state, "--preflight-args", "tests=-x")
    assert result.exit_code == 2
    assert "nur für einen Ablauf mit Vorlauf" in result.stderr
    assert bd.calls == []
    assert _preflight_artifacts(tmp_path) == []


def test_preflight_args_with_map_form_is_call_error(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(
        app,
        [
            "step", "map", "--agent", "codex", "--session", "s",
            "--preflight-args", "tests=-x",
        ],
    )
    assert result.exit_code == 2
    assert "--preflight-args" in result.stderr


def test_repair_finding_names_config_and_preflight_args_way_out(
    bd, tmp_path, monkeypatch
):
    _preflight_project(
        tmp_path,
        checks=(
            f"[{_command('ok', 'pass')}, "
            f"{_command('tests', 'import sys; sys.exit(1)')}]"
        ),
    )
    monkeypatch.chdir(tmp_path)
    result = write_done("implement")
    assert result.exit_code == 1
    assert (
        "Konfiguration: pyproject.toml [tool.ki-dev.handoff.preflight]"
        in result.stdout
    )
    hint = "Einmalig ergänzen: --preflight-args tests=ARGS"
    assert hint in result.stdout


def test_repair_finding_after_correction_failure_has_no_hint(
    bd, tmp_path, monkeypatch
):
    """Eine fehlgeschlagene Korrektur lässt sich nicht per
    --preflight-args umgehen; der Befund nennt nur die Konfiguration."""
    _preflight_project(
        tmp_path,
        corrections=f"[{_command('fmt', 'import sys; sys.exit(3)')}]",
        checks=f"[{_command('tests', 'pass')}]",
    )
    monkeypatch.chdir(tmp_path)
    result = write_done("implement")
    assert result.exit_code == 1
    assert "Konfiguration: pyproject.toml" in result.stdout
    assert "Einmalig ergänzen" not in result.stdout


def test_former_check_args_option_is_gone(bd, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = write_done("implement", '--check-args', 'tests=-x')
    assert result.exit_code == 2
    assert bd.calls == []


def test_review_preflight_skip_is_a_partial_run_without_pass(
    bd, tmp_path, monkeypatch
):
    marker = tmp_path / "lint-gestartet"
    lint = _command("lint", f"open({str(marker)!r}, 'w').close()")
    _preflight_project(
        tmp_path, checks=f"[{_command('tests', 'pass')}, {lint}]"
    )
    monkeypatch.chdir(tmp_path)
    result = write_done(
        "implement", "--preflight-skip", "lint=nur Doku geändert"
    )
    assert result.exit_code == 0, result.stderr
    assert not marker.exists()
    assert "- tests: PASS" in result.stdout
    skipped = "- lint: SKIPPED ausgelassen per --preflight-skip: nur"
    assert skipped in result.stdout
    assert "TEILLAUF:" in result.stdout
    assert "ist PASS ausgeschlossen" in result.stdout


def test_full_review_run_keeps_pass_without_partial_note(
    bd, tmp_path, monkeypatch
):
    _preflight_project(
        tmp_path, checks=f"[{_command('tests', 'pass')}]"
    )
    monkeypatch.chdir(tmp_path)
    result = write_done("implement")
    assert result.exit_code == 0, result.stderr
    assert "TEILLAUF:" not in result.stdout
    assert "PASS oder die stärkste Befundklasse" in result.stdout


@pytest.mark.parametrize(
    ("options", "message"),
    [
        (["--preflight-skip", "fmt=x"], "keine konfigurierte Prüfung"),
        (["--preflight-skip", "lint="], "einzeilig, nichtleer"),
        (
            [
                "--preflight-args", "tests=-x",
                "--preflight-skip", "tests=x",
            ],
            "zugleich",
        ),
    ],
)
def test_invalid_preflight_skip_exit_2_before_any_command(
    bd, tmp_path, monkeypatch, options, message
):
    _preflight_project(
        tmp_path,
        corrections=f"[{_command('fmt', 'pass')}]",
        checks=(
            f"[{_command('tests', 'pass')}, "
            f"{_command('lint', 'pass')}]"
        ),
    )
    monkeypatch.chdir(tmp_path)
    result = write_done("implement", *options)
    assert result.exit_code == 2
    assert message in result.stderr
    assert "Vorlauf:" not in result.stderr
    assert _preflight_artifacts(tmp_path) == []


