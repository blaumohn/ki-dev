from pathlib import Path

import pytest
from typer import Exit

from ki_dev.flow import templates
from ki_dev.handoff.options import (
    PreflightRequest,
    PreflightValues,
    preflight_request,
)
from ki_dev.ops.checks.options import PreflightOptionError
from tests.handoff_fixtures import (
    _command,
    _preflight_project,
)
from tests.handoff_fixtures import (
    bd as bd,
)
from tests.handoff_fixtures import (
    guideline_sources as guideline_sources,
)
from tests.turn_helpers import (
    write_done,
)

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
    result = write_done(
        "implement",
        preflight=PreflightRequest(
            {"tests": ("--skip",)}, {}, parallel=1
        ),
    )
    assert result.exit_code == 0, result.text
    assert "- tests: PASS" in result.text
    assert "[ergänzt per --preflight-args]" in result.text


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
    "value", ["tests", "tests=", "tests=-k 'offen"]
)
def test_invalid_preflight_args_are_rejected(
    capsys, value,
):
    with pytest.raises(Exit) as caught:
        preflight_request(PreflightValues([value], []), preflight=True)
    assert caught.value.exit_code == 2
    assert capsys.readouterr().err.startswith(
        "Aufruf ungültig: --preflight-args"
    )


def test_preflight_args_outside_a_preflight_flow_is_rejected(capsys):
    with pytest.raises(Exit) as caught:
        preflight_request(
            PreflightValues(["tests=-x"], []), preflight=False,
        )
    assert caught.value.exit_code == 2
    assert "nur für einen Ablauf mit Vorlauf" in capsys.readouterr().err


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
        in result.text
    )
    hint = "Einmalig ergänzen: --preflight-args tests=ARGS"
    assert hint in result.text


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
    assert "Konfiguration: pyproject.toml" in result.text
    assert "Einmalig ergänzen" not in result.text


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
        "implement",
        preflight=PreflightRequest(
            {}, {"lint": "nur Doku geändert"}, parallel=1
        ),
    )
    assert result.exit_code == 0, result.text
    assert not marker.exists()
    assert "- tests: PASS" in result.text
    skipped = "- lint: SKIPPED ausgelassen per --preflight-skip: nur"
    assert skipped in result.text
    assert "TEILLAUF:" in result.text
    assert templates.text("turns", "verdict-partial") in result.text
    assert "PASS oder" not in result.text


def test_full_review_run_keeps_pass_without_partial_note(
    bd, tmp_path, monkeypatch
):
    _preflight_project(
        tmp_path, checks=f"[{_command('tests', 'pass')}]"
    )
    monkeypatch.chdir(tmp_path)
    result = write_done("implement")
    assert result.exit_code == 0, result.text
    assert "TEILLAUF:" not in result.text
    assert "PASS oder die stärkste Befundklasse" in result.text


def test_blank_preflight_skip_reason_is_rejected(capsys):
    with pytest.raises(Exit) as caught:
        preflight_request(
            PreflightValues([], ["lint="]), preflight=True
        )
    assert caught.value.exit_code == 2
    assert "einzeilig, nichtleer" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("preflight", "message"),
    [
        (
            PreflightRequest({"tset": ("--skip",)}, {}, parallel=1),
            "tset",
        ),
        (
            PreflightRequest({}, {"fmt": "x"}, parallel=1),
            "keine konfigurierte Prüfung",
        ),
        (
            PreflightRequest(
                {"tests": ("-x",)}, {"tests": "x"}, parallel=1
            ),
            "zugleich",
        ),
    ],
)
def test_invalid_preflight_request_fails_before_any_command(
    bd, tmp_path, monkeypatch, capsys, preflight, message,
):
    _preflight_project(
        tmp_path,
        corrections=f"[{_command('fmt', 'pass')}]",
        checks=(
            f"[{_command('tests', 'pass')}, {_command('lint', 'pass')}]"
        ),
    )
    monkeypatch.chdir(tmp_path)
    with pytest.raises(PreflightOptionError, match=message):
        write_done("implement", preflight=preflight)
    assert "Vorlauf:" not in capsys.readouterr().err
    assert _preflight_artifacts(tmp_path) == []
