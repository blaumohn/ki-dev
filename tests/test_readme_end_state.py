"""Endzustand der README-Starts und deren Aufrufer prüfen."""

import json
import re
import sys
from pathlib import Path

import pytest
from plumbum import local

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "tests/readme/end_state.py"
SCRIPTS = ROOT / "tests/readme"


def run_check(tmp_path, result, run_id="version-fix"):
    log = tmp_path / "start.log"
    log.write_text("Ausgabe davor\n" + json.dumps(
        result, ensure_ascii=False, indent=2
    ) + "\nAusgabe danach\n", encoding="utf-8")
    with local.cwd(ROOT):
        return local[sys.executable].run(
            args=[str(HELPER), str(log), run_id],
            retcode=None, timeout=10,
        )


def result(run_id="version-fix"):
    return {
        "run_id": run_id,
        "status": "paused_interactive",
        "state": "implement",
        "reason": "AgentTurnError: codex: in dieser Prüfung "
        "nicht verfügbar\n",
        "usage": {},
        "profile": {},
    }


@pytest.mark.parametrize("run_id", ["version-fix", "palindrome"])
def test_first_agent_call(tmp_path, run_id):
    code, _, _ = run_check(tmp_path, result(run_id), run_id)
    assert code == 0


@pytest.mark.parametrize(
    "change", ["old", "state", "reason", "missing", "wrong_type"]
)
def test_unexpected_end_state_reports_result(tmp_path, change):
    state = result()
    if change == "old":
        state["phase"] = state.pop("state")
        state["detail"] = state.pop("reason")
    elif change == "state":
        state["state"] = "review"
    elif change == "reason":
        state["reason"] = "anderer Fehler"
    elif change == "missing":
        del state["reason"]
    else:
        state["reason"] = None
    code, _, stderr = run_check(tmp_path, state)
    assert code == 1
    assert repr(state) in stderr


def test_scripts_use_new_fields_and_shared_check():
    for name in ("test_5_starten.sh", "test_9_loesbar.sh",
                 "test_9_ergebnis.sh"):
        text = (SCRIPTS / name).read_text(encoding="utf-8")
        old_access = r'''[\[.(]["'](?:phase|detail)["']'''
        assert not re.search(old_access, text)
        if name != "test_9_ergebnis.sh":
            assert "tests/readme/end_state.py" in text
