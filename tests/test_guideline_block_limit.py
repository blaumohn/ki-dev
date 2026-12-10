"""Grenze des Leitlinienblocks je Repo: ``[guidelines] max_chars``."""

import json

import pytest

from ki_dev.handoff_limit import (
    MAX_DIAGNOSIS_CHARS,
    GuidelineBlockTooLongError,
    check_guideline_length,
)
from ki_dev.ops.context.guideline_config import (
    GuidelineConfigError,
    load_guideline_max_chars,
)
from ki_dev.ops.context.guidelines import render_guideline_block
from ki_dev.ops.context.guidelines_source import load_guidelines
from tests.fake_bd_command import BdScript
from tests.guideline_fixtures import SOURCES, write_guidelines
from tests.handoff_fixtures import write_smoke_preflight
from tests.start_input_helpers import (
    investigate_profile,
    invoke_flow,
    record_calls,
    set_refs,
    start_flow,
)
from tests.test_setup_check import isolated_bd  # noqa: F401
from tests.test_start_inputs import (  # noqa: F401
    _real_start,
    needs_bd,
    without_setup,
    work,
)
from tests.turn_helpers import handoff_of, select_for

RULE = "GEHEIMER-REGELTEXT"
BEAD = {
    "id": "x-1",
    "title": "Titel",
    "description": "Beschreibung",
    "design": "Design",
    "acceptance_criteria": "1. [error] AC",
    "metadata": {
        "handoff": {"source_refs": ["a.md"], "model_tier": "mittel"}
    },
}


def _set_max_chars(root, value):
    path = root / ".ki-dev/config.toml"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace(
        "[guidelines]\n", f"[guidelines]\nmax_chars = {value}\n", 1
    ), encoding="utf-8")


@pytest.fixture
def project(tmp_path, monkeypatch):
    write_guidelines(tmp_path)
    write_smoke_preflight(tmp_path)
    for source in SOURCES:
        path = tmp_path / source.path
        data = json.loads(path.read_text(encoding="utf-8"))
        for section in data["sections"]:
            section["text"] += f"\n{RULE}"
        path.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    fake = tmp_path / "fake"
    fake.mkdir()
    BdScript(fake, stdout=json.dumps([BEAD])).install(monkeypatch)
    return tmp_path


def _block(text):
    """Der Block samt trennendem Zeilenumbruch nach der Basis."""
    return text[text.index("\nLEITLINIEN"):]


def test_block_at_the_limit_is_rendered(project):
    unlimited = handoff_of("implement").text
    size = len(_block(unlimited))
    _set_max_chars(project, size)
    assert handoff_of("implement").text == unlimited


def test_repo_without_limit_renders_the_whole_block(project):
    assert load_guideline_max_chars(project) is None
    sections = select_for(load_guidelines(project), "implement")
    block = render_guideline_block(sections)
    assert RULE in block
    assert handoff_of("implement").text.endswith(block)


def test_block_over_the_limit_is_rejected_with_shares(project):
    size = len(_block(handoff_of("implement").text))
    _set_max_chars(project, size - 1)
    with pytest.raises(GuidelineBlockTooLongError) as caught:
        handoff_of("implement")
    diagnosis = str(caught.value)
    assert f"{size} Zeichen, Grenze {size - 1} " in diagnosis
    assert "[guidelines] max_chars" in diagnosis
    assert "Vorspann " in diagnosis
    assert f"{SOURCES[0].path}#" in diagnosis
    assert RULE not in diagnosis
    assert len(diagnosis) <= MAX_DIAGNOSIS_CHARS


def test_diagnosis_names_shares_largest_first():
    with pytest.raises(GuidelineBlockTooLongError) as caught:
        check_guideline_length(
            5, [("a#klein", 10), ("a#gross", 90)], 50
        )
    diagnosis = str(caught.value)
    assert "105 Zeichen, Grenze 50 " in diagnosis
    assert "Vorspann 5." in diagnosis
    assert "a#gross 90, a#klein 10." in diagnosis
    assert "fester Text" not in diagnosis


def test_long_share_list_stays_within_the_diagnosis_limit():
    sections = [(f"quelle.yaml#abschnitt-{n}", n) for n in range(200)]
    with pytest.raises(GuidelineBlockTooLongError) as caught:
        check_guideline_length(0, sections, 1)
    diagnosis = str(caught.value)
    assert len(diagnosis) <= MAX_DIAGNOSIS_CHARS
    assert "abschnitt-199 199" in diagnosis
    assert "weitere)" in diagnosis


@pytest.mark.parametrize(
    "value", ["0", "-1", '"4600"', "true", "4600.0"]
)
def test_invalid_value_is_a_load_error_with_field_path(
    tmp_path, value
):
    write_guidelines(tmp_path)
    _set_max_chars(tmp_path, value)
    with pytest.raises(
        GuidelineConfigError, match=r"guidelines\.max_chars:"
    ):
        load_guideline_max_chars(tmp_path)
    with pytest.raises(GuidelineConfigError):
        load_guidelines(tmp_path)


def _assert_rejected(tmp_path, result, calls):
    """Exit 2 ohne Agentenaufruf; der Lauf hält ohne Übergabetext."""
    assert result.exit_code == 2, (result.output, result.exception)
    assert calls == []
    status = json.loads(result.stdout)
    assert status["status"] == "stopped"
    assert "Leitlinienblock zu lang" in status["reason"]
    assert "Grenze 10 " in status["reason"]
    stored = [p for p in (tmp_path / "runs").rglob("*") if p.is_file()]
    assert stored
    assert not any(b"LEITLINIEN" in p.read_bytes() for p in stored)


@pytest.mark.usefixtures("without_setup")
def test_start_over_the_limit_exits_2_without_handoff(
    tmp_path, work, monkeypatch,  # noqa: F811
):
    fake = tmp_path / "fake"
    fake.mkdir()
    BdScript(fake, stdout='[{"id": "x-2"}]').install(monkeypatch)
    set_refs(monkeypatch, "bd:2")
    _set_max_chars(work, 10)
    calls = record_calls(monkeypatch)
    path = investigate_profile(tmp_path, work)
    result = start_flow(tmp_path, "investigate", path)
    _assert_rejected(tmp_path, result, calls)


@pytest.mark.real_setup
@needs_bd
def test_real_start_over_the_limit_calls_no_agent(
    tmp_path, work, monkeypatch, isolated_bd,  # noqa: F811
):
    (work / "a.md").touch()
    _set_max_chars(work, 10)
    bead, _, path = _real_start(
        tmp_path, work, monkeypatch, lambda _: "a.md"
    )
    calls = record_calls(monkeypatch)
    result = invoke_flow(
        tmp_path, "investigate", "start", bead, "--profile", str(path),
        "--run-id", "r",
    )
    _assert_rejected(tmp_path, result, calls)
