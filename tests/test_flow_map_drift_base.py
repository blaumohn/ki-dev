"""Schreibzüge der eigenen Rolle verschieben die Driftbasis."""

import json

from typer.testing import CliRunner

from ki_dev.flow.model import load_flow
from ki_dev.runner import cli
from tests.test_flow_map_start import (
    FIX,
    _materialize_profile,
    _refs,
    _written,
)
from tests.test_flow_map_start import project as project
from tests.test_investigate_flow import PASS


def test_manual_write_turns_move_drift_base(
    tmp_path, project, monkeypatch
):
    monkeypatch.setattr(cli, "read_issue", _written(tmp_path))
    ref = _refs(monkeypatch)
    path = _materialize_profile(tmp_path, project, [FIX, PASS])
    path.write_text(path.read_text().replace(
        'executor = "mock"\nanswers = ["{}", "{}", "{}"]',
        'executor = "manual"',
    ))
    app = cli.commands(load_flow("materialize"), tmp_path / "f.toml")
    runs = ["--runs-dir", str(tmp_path / "runs")]
    start = ["start", "x-1", "--profile", str(path), "--run-id"]
    result = CliRunner().invoke(app, [*start, "planung", *runs])
    record = tmp_path / "runs" / "planung" / "record.json"
    # Schreiben, Korrektur, Schreibzug der Phase cut.
    for expected in ("awaiting_input", "awaiting_input", "finished"):
        assert "awaiting_input" in record.read_text(), result.output
        ref["n"] += 1
        result = CliRunner().invoke(
            app, ["resume", "planung", "--answer", "{}", *runs],
        )
        assert result.exit_code == 0, result.output
        data = json.loads(record.read_text())
        assert data["status"] == expected
    assert data["data"]["beads_base"]["value"] == "r3"
    assert data["data"]["run_base"]["beads"]["value"] == "r0"
