"""bd-Adapter der Längengrenzen: Antwortformen und echtes bd."""

import json
import shutil

import pytest
from plumbum import local

from ki_dev.ops.context.bead_limits import (
    LIMITED_FIELDS,
    TooLong,
    beads_config,
    missing_limits,
    too_long,
)
from ki_dev.ops.context.beads_reader import BeadsReadError
from tests.fake_bd_command import BdScript

_NO_STORE = json.dumps({"error": "no_beads_directory"})


@pytest.fixture
def bd(tmp_path, monkeypatch):
    script = BdScript(tmp_path)
    script.install(monkeypatch)
    return script


def test_only_valid_positive_numbers_count():
    limits = {
        "description": "4000", "design": "0",
        "acceptance_criteria": "SECRET",
    }
    assert missing_limits(limits) == (
        ("design", "keine positive ganze Zahl"),
        ("acceptance_criteria", "keine positive ganze Zahl"),
        ("notes", "fehlt"),
    )
    assert missing_limits(dict.fromkeys(LIMITED_FIELDS, "1")) == ()


@pytest.mark.parametrize("value", ["-1", "1.5", " 5", "5\n", ""])
def test_other_number_forms_are_rejected(value):
    limits = dict.fromkeys(LIMITED_FIELDS, "5") | {"notes": value}
    assert missing_limits(limits) == (
        ("notes", "keine positive ganze Zahl"),
    )


def test_missing_store_is_no_config(bd, tmp_path):
    bd.state.update(stdout=_NO_STORE, returncode=1)
    assert beads_config(tmp_path) is None
    assert bd.calls == [["bd", "--readonly", "where", "--json"]]
    assert bd.cwds == [str(tmp_path)]


def test_lint_reports_only_too_long(bd, tmp_path):
    bd.state["stdout"] = json.dumps({"results": [{
        "missing": ["## Acceptance Criteria"],
        "too_long": [
            {"field": "design", "chars": 9, "max": 5, "hint": "teilen"},
            {"field": "notes", "chars": 3, "max": 2},
        ],
    }]})
    assert too_long("x-1", tmp_path) == (
        TooLong("design", 9, 5, "teilen"),
        TooLong("notes", 3, 2, None),
    )
    assert bd.calls == [["bd", "--readonly", "lint", "x-1", "--json"]]


@pytest.mark.parametrize("results", [
    None, [], [{"missing": ["x"]}],
])
def test_lint_without_length_finding(bd, tmp_path, results):
    bd.state["stdout"] = json.dumps({"results": results})
    assert too_long("x-1", tmp_path) == ()


@pytest.mark.parametrize(("stdout", "code"), [
    ("SECRET", 0),
    ('{"SECRET": 1}', 0),
    ('{"results": "SECRET"}', 0),
    ('{"results": [{"too_long": [{"field": "SECRET"}]}]}', 0),
    ('{"results": null, "x": "SECRET"}', 3),
])
def test_unusable_lint_answer_hides_raw_output(
    bd, tmp_path, stdout, code,
):
    bd.state.update(stdout=stdout, returncode=code, stderr="SECRET")
    with pytest.raises(BeadsReadError) as caught:
        too_long("x-1", tmp_path)
    assert str(caught.value).startswith("bd lint ")
    assert "SECRET" not in str(caught.value)


@pytest.mark.parametrize(("stdout", "code"), [
    ("SECRET", 0),
    ('{"error": "SECRET"}', 1),
    (_NO_STORE, 2),
    ('{"path": 7}', 0),
])
def test_unusable_where_answer_is_no_missing_store(
    bd, tmp_path, stdout, code,
):
    bd.state.update(stdout=stdout, returncode=code)
    with pytest.raises(BeadsReadError) as caught:
        beads_config(tmp_path)
    assert str(caught.value).startswith("bd where ")
    assert "SECRET" not in str(caught.value)


@pytest.mark.skipif(shutil.which("bd") is None, reason="bd fehlt")
def test_real_bd_reads_limits_of_config_file(tmp_path):
    home = tmp_path / "home"
    work = tmp_path / "work"
    work.mkdir()
    with local.env(
        HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"),
        BEADS_DIR="", BEADS_DB="", BD_DB="",
    ):
        assert beads_config(work) is None
        local["git"].run(args=["-C", work, "init", "-q"], timeout=10)
        bd = local["bd"]
        for args in (
            ["init", "--quiet", "--prefix", "t", "--skip-agents",
             "--skip-hooks", "--stealth", "--non-interactive"],
            ["config", "set", "lint.max-chars.design", "10"],
            ["config", "set", "lint.max-chars-hint.design", "teilen"],
        ):
            bd.run(args, cwd=work, timeout=30)
        config = beads_config(work)
        assert config.file == work / ".beads" / "config.yaml"
        assert dict(config.limits) == {"design": "10"}
        assert (config.known, config.rejects) == (True, False)
        bead = bd.run(
            ["create", "x", "--design", "ä" * 11, "--silent"],
            cwd=work, timeout=30,
        )[1].strip()
        assert too_long(bead, work) == (
            TooLong("design", 11, 10, "teilen"),
        )
        bd.run(["config", "set", "validation.max-chars", "error"],
               cwd=work, timeout=30)
        assert beads_config(work).rejects


def _switch_answers(monkeypatch, entries):
    """``bd where`` und ``bd config show`` je Befehl beantworten."""
    from ki_dev.ops.context import bead_limits

    def run_bd(args, workdir):
        if "where" in args:
            return 0, json.dumps({"path": "/s/.beads"}), ""
        return 0, json.dumps(entries), ""

    monkeypatch.setattr(bead_limits, "run_bd", run_bd)


@pytest.mark.parametrize(
    ("source", "value", "known", "rejects", "env"), [
    ("config.yaml", "error", True, True, None),
    ("config.yaml", "warn", True, False, None),
    ("database", "error", True, False, None),
    ("env: BD_VALIDATION_MAX_CHARS", "error", True, False,
     "BD_VALIDATION_MAX_CHARS"),
    ("default", "none", True, False, None),
    (None, None, False, False, None),
])
def test_switch_counts_only_error_from_config_file(
    monkeypatch, tmp_path, source, value, known, rejects, env,
):
    entries = [{"key": "lint.max-chars.design", "value": "9",
                "source": "config.yaml"}]
    if source is not None:
        entries.append({"key": "validation.max-chars", "value": value,
                        "source": source})
    _switch_answers(monkeypatch, entries)
    config = beads_config(tmp_path)
    assert (config.known, config.rejects) == (known, rejects)
    assert config.switch_env == env
    assert dict(config.limits) == {"design": "9"}
