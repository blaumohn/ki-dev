"""Basisgrenze bei der Projektion von Übergaben."""

import json
import re
import sys
from pathlib import Path

import pytest
from typer import Exit

from ki_dev.flow.model import load_flow
from ki_dev.handoff.boundary import base_limit
from ki_dev.handoff_limit import (
    MAX_DIAGNOSIS_CHARS,
    HandoffBaseTooLongError,
)
from ki_dev.handoff_limit_config import LimitConfigInvalidError
from ki_dev.ops.context.guidelines import (
    render_guideline_block,
)
from ki_dev.ops.context.guidelines_source import load_guidelines
from tests.fake_bd_command import BdScript
from tests.guideline_fixtures import SOURCES, write_guidelines
from tests.handoff_fixtures import write_smoke_preflight
from tests.start_input_helpers import (
    investigate_profile,
    record_calls,
    set_refs,
    start_flow,
)
from tests.test_start_inputs import without_setup, work  # noqa: F401
from tests.turn_helpers import (
    flow_name,
    handoff_of,
    select_for,
    write_done,
)

TITLE = "Titel GEHEIMER-TITELTEXT"
TABLE = "[tool.ki-dev.handoff]\n"
FULL = {
    "id": "x-1",
    "title": TITLE,
    "description": "Beschreibung",
    "design": "Design",
    "acceptance_criteria": "1. [error] AC",
    "metadata": {
        "handoff": {
            "source_refs": ["a.md#L1-L2"],
            "model_tier": "mittel",
        }
    },
}


def _config(root: Path, text: str) -> None:
    (root / "pyproject.toml").write_text(text, encoding="utf-8")


def _limit(root: Path, value) -> None:
    write_smoke_preflight(root, f"{TABLE}base_max_chars = {value}\n")


@pytest.fixture(autouse=True)
def project(tmp_path, monkeypatch):
    write_guidelines(tmp_path)
    monkeypatch.chdir(tmp_path)
    # Die Testhelfer laden alle Abläufe einmal. Das muss vor dem
    # Setzen einer Grenze geschehen, die die Ablaufprüfung ablehnt.
    flow_name("implement")
    return tmp_path


@pytest.fixture
def bd(monkeypatch, tmp_path_factory):
    fake = BdScript(
        tmp_path_factory.mktemp("bd"), stdout=json.dumps([FULL])
    )
    fake.install(monkeypatch)
    return fake


def _handoff(state: str):
    return handoff_of(state)


def _measured_base(project, state: str) -> int:
    """Zeichenzahl der Basis aus der Diagnose einer Übergröße."""
    _limit(project, 1)
    with pytest.raises(HandoffBaseTooLongError) as caught:
        _handoff(state)
    return int(
        re.search(r"(\d+) Zeichen, Grenze", str(caught.value))[1]
    )


# --- Bead-Form ------------------------------------------------------


@pytest.mark.parametrize(
    ("state", "limit"),
    [
        ("map", 1),
        ("graph", 1),
        # Kleinste Grenze über der Rückmeldungsgrenze der Phase.
        ("materialize", 1001),
        ("implement", 1),
        ("map.review", 1),
        ("materialize.review", 1001),
    ],
)
def test_overlong_base_is_rejected(bd, project, state, limit):
    _limit(project, limit)
    with pytest.raises(HandoffBaseTooLongError) as caught:
        _handoff(state)
    diagnosis = str(caught.value)
    assert re.search(rf"\d+ Zeichen, Grenze {limit} ", diagnosis)
    assert "base_max_chars" in diagnosis
    assert len(diagnosis) <= MAX_DIAGNOSIS_CHARS + 1
    assert "GEHEIMER-TITELTEXT" not in diagnosis


def test_boundary_equal_is_allowed_and_one_less_is_rejected(
    bd, project
):
    size = _measured_base(project, "implement")
    _limit(project, size)
    ok = _handoff("implement")
    assert ok.exit_code == 0
    assert ok.text.index("\nLEITLINIEN") == size
    _limit(project, size - 1)
    with pytest.raises(HandoffBaseTooLongError):
        _handoff("implement")


def test_guidelines_do_not_count_to_the_base(bd, project):
    size = _measured_base(project, "implement")
    _limit(project, size)
    text = _handoff("implement").text
    assert text.startswith("Schritt: implement\n")
    assert len(text) > size


def test_default_5000_applies_without_configured_limit(bd, project):
    write_smoke_preflight(project)
    assert _handoff("implement").exit_code == 0
    bd.state["stdout"] = json.dumps([FULL | {"title": "T" * 6000}])
    with pytest.raises(HandoffBaseTooLongError):
        _handoff("implement")


def test_parent_context_counts_and_is_named_by_index(bd, project):
    epic = {
        "id": "ep",
        "title": "E",
        "description": "D",
        "issue_type": "epic",
        "metadata": {"handoff": {"parent_context": "Ziel-Text " * 20}},
    }
    child = FULL | {
        "dependencies": [
            {"id": "ep", "dependency_type": "parent-child"}
        ]
    }
    bd.state["graph"] = {"x-1": child, "ep": epic}
    bd.state["stdout"] = ""
    _limit(project, 1)
    with pytest.raises(HandoffBaseTooLongError) as caught:
        _handoff("implement")
    assert "parent_context[0]" in str(caught.value)
    assert "Ziel-Text" not in str(caught.value)


@pytest.mark.parametrize(
    "text",
    [
        "base_max_chars = 0",
        "base_max_chars = -3",
        "base_max_chars = true",
        "base_max_chars = 5000.0",
        'base_max_chars = "5000"',
        "base_max_chars = [1]",
    ],
)
def test_invalid_value_fails_before_reading_beads(bd, project, text):
    _config(project, f"{TABLE}{text}\n")
    with pytest.raises(LimitConfigInvalidError) as caught:
        _handoff("implement")
    assert "tool.ki-dev.handoff.base_max_chars" in str(caught.value)
    assert bd.calls == []


@pytest.mark.parametrize(
    "text", ["tool = 7\n", "[tool.ki-dev]\nhandoff = 1\n", "[kaputt\n"]
)
def test_wrong_table_or_defective_toml_is_rejected(project, text):
    _config(project, text)
    with pytest.raises(Exit) as caught:
        base_limit()
    assert caught.value.exit_code == 2


def test_unreadable_configuration_is_reported(project):
    (project / "pyproject.toml").mkdir()
    with pytest.raises(Exit) as caught:
        base_limit()
    assert caught.value.exit_code == 1


def test_non_default_valid_value_is_effective(bd, project):
    _limit(project, 9999)
    bd.state["stdout"] = json.dumps([FULL | {"title": "T" * 6000}])
    assert _handoff("implement").exit_code == 0


@pytest.mark.usefixtures("without_setup")
def test_start_over_the_base_limit_exits_2_without_handoff(
    tmp_path, work, monkeypatch,  # noqa: F811
):
    fake = tmp_path / "fake"
    fake.mkdir()
    BdScript(fake, stdout='[{"id": "x-2"}]').install(monkeypatch)
    set_refs(monkeypatch, "bd:2")
    calls = record_calls(monkeypatch)
    path = investigate_profile(tmp_path, work)
    # Erst laden, dann begrenzen: sonst endet schon die Ablaufprüfung
    # mit Exit 2.
    flow = load_flow("investigate")
    # Der Lauf liest die Grenze im Arbeitsordner des Profils.
    config = work / "pyproject.toml"
    text = config.read_text(encoding="utf-8")
    _config(work, f"{text}{TABLE}base_max_chars = 10\n")

    result = start_flow(tmp_path, flow, path)

    assert result.exit_code == 2, (result.output, result.exception)
    assert calls == []
    status = json.loads(result.stdout)
    assert status["status"] == "stopped"
    assert "Basisübergabe zu lang" in status["reason"]
    assert "Grenze 10 " in status["reason"]
    assert "Anteile (Zeichen):" in status["reason"]
    stored = [p for p in (tmp_path / "runs").rglob("*") if p.is_file()]
    assert stored
    assert not any(b"LEITLINIEN" in p.read_bytes() for p in stored)


# --- Build-Review: Grenze vor dem Vorlauf ---------------------------


def _review_project(project: Path, limit: int | str) -> Path:
    marker = project / "vorlauf-lief"
    code = f"open({str(marker)!r}, 'w').close()"
    argv = json.dumps([sys.executable, "-c", code])
    _config(
        project,
        f"{TABLE}base_max_chars = {limit}\n"
        "[tool.ki-dev.handoff.preflight]\n"
        "corrections = []\n"
        "[[tool.ki-dev.handoff.preflight.checks]]\n"
        f'name = "marker"\nargv = {argv}\ntimeout_s = 10\n',
    )
    return marker


def test_review_over_limit_fails_after_the_preflight(bd, project):
    """Welche Übergabe ein beantworteter Zustand auslöst, zeigt erst
    der Ablauf: die Grenze greift an der ausgegebenen Übergabe."""
    marker = _review_project(project, 1)
    with pytest.raises(
        HandoffBaseTooLongError, match="Zeichen, Grenze 1"
    ):
        write_done("implement")
    assert marker.exists()


def test_review_report_is_not_counted_and_guidelines_follow(
    bd, project
):
    marker = _review_project(project, 100000)
    full = write_done("implement").text
    size = full.index("PRUEFBERICHT")
    marker.unlink()
    _review_project(project, size)
    ok = write_done("implement")
    assert ok.exit_code == 0
    assert marker.exists()
    assert len(ok.text) > size
    _review_project(project, size - 1)
    with pytest.raises(HandoffBaseTooLongError):
        write_done("implement")


def _enlarge_guidelines(project: Path, filler: str) -> None:
    for source in SOURCES:
        path = project / source.path
        data = json.loads(path.read_text(encoding="utf-8"))
        for section in data["sections"]:
            section["text"] += "\n" + filler
        path.write_text(json.dumps(data), encoding="utf-8")


def test_review_base_at_limit_keeps_large_report_and_guidelines(
    bd, project
):
    """AC2: Basis exakt 5000, Bericht und mehr als 17000 Zeichen
    Leitlinien vollständig und nicht mitgezählt."""
    filler = "F" * 6000
    _enlarge_guidelines(project, filler)
    _review_project(project, 5000)
    bd.state["stdout"] = json.dumps([FULL | {"title": "x"}])
    short = write_done("implement").text.index("PRUEFBERICHT")
    title = "x" + "ä" * (5000 - short)
    bd.state["stdout"] = json.dumps([FULL | {"title": title}])
    result = write_done("implement")
    assert result.exit_code == 0, result.text
    out = result.text
    assert out.index("PRUEFBERICHT") == 5000
    for line in (
        "PRUEFBERICHT vorlauf-start=",
        "- marker: PASS",
        "Vollständig: .local/handoff/preflight/",
        "Hinweis: Der Bericht gilt für den Stand",
    ):
        assert line in out[5000:]
    sections = select_for(load_guidelines(project), "implement.review")
    block = render_guideline_block(sections)
    assert out.endswith(block)
    assert out.count(filler) == len(sections)
    assert all(section.text in out for section in sections)
    assert sum(len(section.text) for section in sections) >= 17000


def test_review_invalid_configuration_blocks_before_preflight(
    bd, project
):
    marker = _review_project(project, "0")
    with pytest.raises(LimitConfigInvalidError):
        write_done("implement")
    assert not marker.exists()
    assert bd.calls == []



# --- Anteil Prüfbefehle ---------------------------------------------

SECRET_COMMAND = "GEHEIMERBEFEHL"


def _check_diagnosis(project: Path, length: int, state="implement"):
    """Diagnose mit einem Prüfbefehl, dessen argv-Argument ``length``
    Zeichen hat."""
    argument = SECRET_COMMAND + "x" * (length - len(SECRET_COMMAND))
    argv = json.dumps(["echo", argument])
    _config(
        project,
        f"{TABLE}base_max_chars = 1\n"
        "[tool.ki-dev.handoff.preflight]\ncorrections = []\n"
        "[[tool.ki-dev.handoff.preflight.checks]]\n"
        f'name = "lang"\ntimeout_s = 10\nargv = {argv}\n',
    )
    with pytest.raises(HandoffBaseTooLongError) as caught:
        _handoff(state)
    return str(caught.value)


def _shares(diagnosis: str) -> tuple[int, dict[str, int], list[str]]:
    """Gesamtzahl, Anteile und ihre Reihenfolge in der Diagnose."""
    total = int(re.search(r"(\d+) Zeichen, Grenze", diagnosis)[1])
    listed = re.search(r"Anteile \(Zeichen\): (.*)\.$", diagnosis)[1]
    assert "weitere" not in listed
    pairs = [item.rsplit(" ", 1) for item in listed.split(", ")]
    shares = {name: int(size) for name, size in pairs}
    return total, shares, [name for name, _ in pairs]


def test_check_commands_are_a_share_of_their_own(bd, project):
    diagnosis = _check_diagnosis(project, 3000)
    total, shares, order = _shares(diagnosis)
    assert shares["Prüfbefehle"] >= 3000
    assert order.index("Prüfbefehle") < order.index("fester Text")
    assert sum(shares.values()) == total
    assert SECRET_COMMAND not in diagnosis


def test_check_share_grows_exactly_with_the_argument(bd, project):
    _, before, _ = _shares(_check_diagnosis(project, 3000))
    _, after, _ = _shares(_check_diagnosis(project, 3037))
    assert after["Prüfbefehle"] == before["Prüfbefehle"] + 37
    assert after["fester Text"] == before["fester Text"]


def test_handoff_without_checks_block_has_no_check_share(bd, project):
    diagnosis = _check_diagnosis(project, 3000, state="map")
    assert "Anteile (Zeichen)" in diagnosis
    assert "Prüfbefehle" not in diagnosis
