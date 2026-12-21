"""Ausgelieferte Leitlinie Ablaufentwurf (``ki_dev:ablaufentwurf``):
Bereich über die Leitlinienquellen des Repos."""

import json
import re
import shutil
from dataclasses import replace
from pathlib import Path, PurePosixPath

import pytest
from typer import Exit

from ki_dev.flow.model import load_flow
from ki_dev.handoff.boundary import guideline_choice
from ki_dev.handoff.setup_check import SetupError, check_setup
from ki_dev.ops.context.bead_input import (
    BeadInput,
    BeadInputInvalidError,
    GuidelineLevel,
)
from ki_dev.ops.context.guideline_config import (
    GuidelineConfigError,
    load_guideline_sources,
)
from ki_dev.ops.context.guidelines import (
    GuidelineContractError,
    GuidelineSource,
    guideline_shares,
    select_guidelines,
)
from ki_dev.ops.context.guidelines_source import load_guidelines
from ki_dev.runner.turns import declared_turns
from tests.guideline_fixtures import guideline_data
from tests.test_setup_check import _store, isolated_bd  # noqa: F401
from tests.two_phase_fixtures import two_phase_flow

REPO = Path(__file__).resolve().parents[1]
SHIPPED = "ki_dev:ablaufentwurf"
FLOWS = ("materialize", "investigate", "implement")
LIMIT = 1500
needs_bd = pytest.mark.skipif(
    shutil.which("bd") is None, reason="bd fehlt"
)


def _repo(root: Path, *, shipped: bool, own: bool = True) -> Path:
    """Test-Repo: eigene Pfadquelle (Verwendung) und/oder die
    ausgelieferte Quelle (Paket); nie eine Leitlinie von ki-dev."""
    root.mkdir(parents=True, exist_ok=True)
    entries = []
    if own:
        data = guideline_data("Eigen", (*FLOWS, "second"))
        (root / "eigen.yaml").write_text(json.dumps(data), "utf-8")
        entries.append('{ yaml = "eigen.yaml", document = "eigen.md" }')
    if shipped:
        entries.append(f'{{ shipped = "{SHIPPED}" }}')
    config = root / ".ki-dev/config.toml"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(
        f"[guidelines]\nsources = [{', '.join(entries)}]\n", "utf-8"
    )
    return root


def _choose(flow, key):
    turn = next(t for t in declared_turns(flow) if t.key == key)
    return guideline_choice(flow, BeadInput())(turn, BeadInput())


def _guided(flow):
    return [
        t.key for t in declared_turns(flow) if "guidelines" in t.context
    ]


def _shipped_ids(sections):
    return [s.id for s in sections if s.source == SHIPPED]


@pytest.fixture
def paket(tmp_path):
    """Paket-Repo: nur die ausgelieferte Quelle, keine Datei dazu."""
    return _repo(tmp_path / "paket", shipped=True, own=False)


def _shipped_document(root: Path):
    (document,) = load_guidelines(root)
    assert str(document.source.path) == SHIPPED
    return document


# AC1: Verwendung erhält nichts aus Ablaufentwurf

@pytest.mark.parametrize("name", FLOWS)
def test_usage_repo_gets_no_flow_design(tmp_path, monkeypatch, name):
    monkeypatch.chdir(_repo(tmp_path / "nutzung", shipped=False))
    flow = load_flow(name)
    for key in _guided(flow):
        sections = _choose(flow, key)
        assert sections, key
        assert _shipped_ids(sections) == [], key


# AC2, AC3: Paket-Repo erhält Anforderungen; Prüffragen nur im Review

@pytest.mark.parametrize("name", FLOWS)
def test_package_repo_gets_requirements_and_review_questions(
    paket, monkeypatch, name,
):
    monkeypatch.chdir(paket)
    flow = load_flow(name)
    for key in _guided(flow):
        sections = _choose(flow, key)
        sources = {s.source for s in sections}
        assert not [s for s in sources if "technikleitlinie" in s]
        expected = ["anforderungen", "paketbau"]
        if key.endswith(".review"):
            expected.append("pruefungen")
        else:
            expected.append("pakettests")
        assert _shipped_ids(sections) == expected, key


# AC4: jede Anforderung nennt ihre Quelle

def test_each_requirement_names_its_source(paket):
    text = dict(_shipped_document(paket).sections)["anforderungen"]
    items = re.split(r"\n(?=\d+\. )", text.split("\n\n")[-1])
    assert len(items) == 6
    for item in (" ".join(item.split()) for item in items):
        assert re.search(
            r"\((?:Folgerung aus )?(README „[^“]+“|docs/zitate\.toml"
            r"|[a-z]+#[a-z-]+|paketbau)\)", item,
        ), item


# AC5: höchstens 1 500 Zeichen je Turn, auch unter dem Pfadschlüssel

@pytest.mark.parametrize("key", [SHIPPED, "src/ki_dev/leitlinien/"
                                 "ablaufentwurf.de.yaml"])
def test_share_per_turn_stays_within_limit(paket, key):
    document = _shipped_document(paket)
    document = replace(
        document, source=GuidelineSource(PurePosixPath(key), None)
    )
    for role in document.roles:
        sections = select_guidelines((document,), role)
        _, shares = guideline_shares(sections)
        assert sum(size for _, size in shares) <= LIMIT, role


# AC6: Paketbau steht in Ablaufentwurf, nicht in technikleitlinie

def test_package_building_moved_out_of_technical_guideline(paket):
    technik = next(
        d for d in load_guidelines(REPO)
        if d.source.path.name == "technikleitlinie.de.yaml"
    )
    moved = ('ops = "./NAME"', "Paket → Gerüst", "jede Phase liefert")
    ablaeufe = dict(technik.sections)["ablaeufe"]
    paketbau = dict(_shipped_document(paket).sections)["paketbau"]
    for phrase in moved:
        assert phrase not in ablaeufe
        assert phrase in paketbau


# AC7, AC8: Ersatzpfad für eigene Paketabläufe und sein Gegenfall

def test_package_flow_turn_without_entry_gets_nothing(
    paket, monkeypatch,
):
    monkeypatch.chdir(paket)
    flow = replace(two_phase_flow(), root=Path.cwd())
    for key in ("second.write", "materialize.review"):
        assert _shipped_ids(_choose(flow, key)) == []


def test_package_flow_keeps_own_sources(tmp_path, monkeypatch):
    monkeypatch.chdir(_repo(tmp_path / "beides", shipped=True))
    flow = replace(two_phase_flow(), root=Path.cwd())
    sections = _choose(flow, "second.review")
    assert {s.source for s in sections} == {"eigen.yaml"}


def _selecting(source: str) -> BeadInput:
    return BeadInput(guideline_levels=(
        GuidelineLevel("x-1", {source: (("anforderungen",), ())}),
    ))


def test_package_flow_rejects_bead_choice_from_shipped(
    tmp_path, monkeypatch,
):
    monkeypatch.chdir(_repo(tmp_path / "beides", shipped=True))
    flow = replace(two_phase_flow(), root=Path.cwd())
    with pytest.raises(BeadInputInvalidError) as caught:
        guideline_choice(flow, _selecting(SHIPPED))
    assert caught.value.problems == (
        f"Bead x-1: metadata.handoff.guidelines[{SHIPPED}]: "
        "unbekannte Leitlinienquelle",
    )


def test_package_flow_rejects_shipped_choice_of_later_bead(
    tmp_path, monkeypatch,
):
    monkeypatch.chdir(_repo(tmp_path / "beides", shipped=True))
    flow = replace(two_phase_flow(), root=Path.cwd())
    turn = next(
        t for t in declared_turns(flow) if t.key == "second.review"
    )
    choose = guideline_choice(flow, BeadInput())
    with pytest.raises(BeadInputInvalidError, match="unbekannte Leit"):
        choose(turn, _selecting(SHIPPED))


def test_shipped_flow_applies_bead_choice_from_shipped(
    tmp_path, monkeypatch,
):
    monkeypatch.chdir(_repo(tmp_path / "beides", shipped=True))
    flow = load_flow("implement")
    turn = next(
        t for t in declared_turns(flow) if t.key == "implement.write"
    )
    issue = BeadInput(guideline_levels=(
        GuidelineLevel("x-1", {SHIPPED: ((), ("anforderungen",))}),
    ))
    sections = guideline_choice(flow, issue)(turn, issue)
    assert _shipped_ids(sections) == ["paketbau", "pakettests"]


def test_shipped_flow_turn_without_entry_fails(
    paket, monkeypatch, capsys,
):
    monkeypatch.chdir(paket)
    with pytest.raises(Exit) as caught:
        _choose(two_phase_flow(), "second.write")
    assert caught.value.exit_code == 2
    err = capsys.readouterr().err
    assert f"Leitlinienquelle ungültig: {SHIPPED}" in err
    assert "roles.second.write: Eintrag fehlt" in err


# Wirkorte: Leseverweis auf den Systementwurf nur in materialize.review

SYSTEMENTWURF = "docs/systementwurf.de.md"


def _wirkorte(documents, role):
    sections = select_guidelines(documents, role)
    assert sections, role
    return [s for s in sections if SYSTEMENTWURF in s.text]


def test_only_materialize_review_points_to_system_design():
    documents = load_guidelines(REPO)
    (section,) = _wirkorte(documents, "materialize.review")
    assert section.id == "wirkorte"
    assert section.source.endswith("technikleitlinie.de.yaml")
    for role in ("materialize.write", "materialize.again",
                 "implement.review", "investigate.review"):
        assert _wirkorte(documents, role) == [], role


def test_repo_without_technical_guideline_gets_no_system_design(
    tmp_path,
):
    names = ("programmierleitlinie", "arbeitsregeln")
    entries = []
    for name in names:
        yaml = f".ki-dev/leitlinien/{name}.de.yaml"
        (tmp_path / yaml).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / yaml, tmp_path / yaml)
        entries.append(f'{{ yaml = "{yaml}", document = "{name}.md" }}')
    entries.append(f'{{ shipped = "{SHIPPED}" }}')
    (tmp_path / ".ki-dev/config.toml").write_text(
        f"[guidelines]\nsources = [{', '.join(entries)}]\n", "utf-8"
    )
    documents = load_guidelines(tmp_path)
    assert len(documents) == 3
    assert _wirkorte(documents, "materialize.review") == []


# AC9: unbekannte Quelle ki_dev:NAME

def _unknown(root: Path) -> Path:
    _repo(root, shipped=False, own=False)
    (root / ".ki-dev/config.toml").write_text(
        '[guidelines]\nsources = [{ shipped = "ki_dev:unbekannt" }]\n'
    )
    return root


def test_unknown_shipped_name_is_load_error_with_field_path(tmp_path):
    with pytest.raises(GuidelineContractError) as caught:
        load_guidelines(_unknown(tmp_path / "x"))
    assert caught.value.problems == (
        "guidelines.sources[0].shipped: von ki-dev nicht ausgeliefert",
    )


def test_unknown_shipped_name_exits_2(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(_unknown(tmp_path / "x"))
    with pytest.raises(Exit) as caught:
        _choose(load_flow("implement"), "implement.write")
    assert caught.value.exit_code == 2
    assert "guidelines.sources[0].shipped" in capsys.readouterr().err


@pytest.mark.parametrize("entry", [
    '{ shipped = "ablaufentwurf" }',
    f'{{ shipped = "{SHIPPED}", document = "a.md" }}',
])
def test_malformed_shipped_entry_names_field_path(tmp_path, entry):
    root = _repo(tmp_path / "x", shipped=False, own=False)
    (root / ".ki-dev/config.toml").write_text(
        f"[guidelines]\nsources = [{entry}]\n"
    )
    with pytest.raises(GuidelineConfigError, match=r"sources\[0\]"):
        load_guideline_sources(root)


# AC10 [real]: Einrichtungsprüfung ohne Datei im Repo

@pytest.mark.real_setup
@needs_bd
def test_real_setup_accepts_shipped_source_without_file(tmp_path):
    work = _repo(tmp_path / "work", shipped=True, own=False)
    _store(work)
    assert not list(work.rglob("ablaufentwurf*"))
    check_setup(load_flow("implement"), work, True)


@pytest.mark.real_setup
@needs_bd
def test_real_setup_reports_unknown_shipped_name(tmp_path):
    work = _unknown(tmp_path / "work")
    _store(work)
    with pytest.raises(SetupError, match=r"sources\[0\]\.shipped"):
        check_setup(load_flow("implement"), work, True)
