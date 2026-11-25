"""Startprüfung der Abnahmekriterien im implement-Ablauf."""

import json

import pytest

from ki_dev.ops.context.bead_input import (
    BeadInput,
    BeadInputInvalidError,
)
from ki_dev.runner import cli
from tests.handoff_fixtures import FULL, write_smoke_preflight
from tests.handoff_fixtures import bd as bd
from tests.handoff_fixtures import (
    guideline_sources as guideline_sources,
)
from tests.test_runner_cli_package import (
    invoke,
    profile,
    writing_mock,
)
from tests.test_runner_cli_package import project as project
from tests.turn_helpers import handoff_of


@pytest.mark.parametrize(
    ("criteria", "message"),
    [
        ("Ein Kriterium [error]", "nicht nummeriert"),
        (
            "1. Normalfall\n3. [error] Fehler",
            "Nummerierung muss fortlaufend bei 1 beginnen",
        ),
        (
            "1. Normalfall",
            "acceptance_criteria: kein Kriterium mit [error]; ohne "
            'solchen Fall ausdrücklich: "[error] entfällt: Grund"',
        ),
    ],
)
def test_invalid_criteria_block_first_handoff(bd, criteria, message):
    bd.state["stdout"] = json.dumps([
        FULL | {"acceptance_criteria": criteria}
    ])
    with pytest.raises(BeadInputInvalidError) as caught:
        handoff_of("implement")
    assert message in str(caught.value)


def test_valid_criteria_allow_first_handoff(bd, tmp_path):
    write_smoke_preflight(tmp_path)
    result = handoff_of("implement")
    assert result.exit_code == 0, result.text
    assert result.text.startswith("Schritt: implement\n")


def test_missing_marker_blocks_before_agent(
    tmp_path, project, monkeypatch
):
    monkeypatch.setattr(
        cli, "read_issue", lambda *_: BeadInput(
            id="x-1", title="Titel", description="Beschreibung",
            design="Design", acceptance_criteria="1. Normalfall",
        ),
    )
    calls = writing_mock(monkeypatch)
    path = profile(tmp_path, project)
    result = invoke(tmp_path, "start", "x-1", "--profile", str(path))
    assert calls == []
    assert "kein Kriterium mit [error]" in result.output
    assert json.loads(result.stdout)["status"] != "finished"
