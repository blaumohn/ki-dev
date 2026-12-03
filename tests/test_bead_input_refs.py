"""Formen der Quellen bei der Startprüfung, ohne echtes bd."""

import json

import pytest

from ki_dev.flow.model import load_flow
from ki_dev.handoff import start_inputs
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.context.beads_reader import (
    BeadNotFoundError,
    BeadsReadError,
    bead_exists,
    read_issue,
)
from ki_dev.ops.context.beads_scope import bead_ref_id
from tests.fake_bd_command import BdScript

NOT_FOUND = json.dumps(
    {"error": "no issues found matching the provided IDs"}
)


def _findings(tmp_path, refs, flow="investigate"):
    issue = BeadInput(
        id="x-y-1", title="Auftrag", description="Beschreibung",
        source_refs=refs,
    )
    return start_inputs.check_sources(load_flow(flow), issue, tmp_path)


@pytest.fixture
def asked(monkeypatch):
    """Jeder Vorgang fehlt; die Liste nennt die erfragten IDs."""
    ids = []
    monkeypatch.setattr(
        start_inputs, "bead_exists",
        lambda bead_id, _: ids.append(bead_id) is not None,
    )
    return ids


@pytest.mark.parametrize("ref", [
    "Notiz im Auftrag", "docs/fehlt.md und mehr", "bd:x-y-9 offen",
    "~/fehlt/datei.md", "~nutzer/datei", "git:abc123/datei",
    "http://example.invalid/seite", "https://example.invalid/a#b",
    "fehlt.md", "fehlt.md#teil/abschnitt", "paket@1.0/datei",
    "docs/fehlt.py:12", "/nicht/vorhanden", "../fehlt/datei",
    "docs/../fehlt", "origin/main..HEAD", "docs/a..b.md",
    "bd:anderes-9", "bd:x-9#anker",
])
def test_unchecked_forms_never_halt(tmp_path, asked, ref):
    assert _findings(tmp_path, [ref]) == []
    assert asked == []


@pytest.mark.parametrize(("ref", "bead_id"), [
    ("bd:9", "x-y-9"), ("bd:x-y-9", "x-y-9"),
    ("bd:9#anker", "x-y-9"), ("bd:9.2", "x-y-9.2"),
])
def test_bead_of_own_project_is_resolved(tmp_path, asked, ref, bead_id):
    [finding] = _findings(tmp_path, ["Freitext hier", ref])
    assert asked == [bead_id]
    assert finding.startswith(
        f"- metadata.handoff.source_refs[1]: {ref!r}: "
    )
    assert f"Vorgang {bead_id} gibt es nicht" in finding


@pytest.mark.parametrize("ref", [
    "docs/fehlt.md", "docs/fehlt/", ".local/var/fehlt.md#teil",
    "docs/vorhanden.md/darunter", "docs/" + "n" * 5000,
])
def test_missing_path_is_reported(tmp_path, asked, ref):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "vorhanden.md").touch()
    [finding] = _findings(tmp_path, [ref])
    assert "source_refs[0]" in finding
    assert "fehlt im Arbeitsordner" in finding


@pytest.mark.parametrize("ref", [
    "docs/vorhanden.md", "docs/vorhanden.md#teil:1@a", "docs/ordner",
    "docs/ordner/#anker", "./docs/vorhanden.md",
])
def test_existing_path_passes(tmp_path, ref):
    (tmp_path / "docs" / "ordner").mkdir(parents=True)
    (tmp_path / "docs" / "vorhanden.md").touch()
    assert _findings(tmp_path, [ref]) == []


@pytest.mark.parametrize("refs", [None, [], "docs/fehlt", [3]])
def test_invalid_field_is_left_to_the_handoff_check(tmp_path, refs):
    assert _findings(tmp_path, refs) == []


def test_flow_without_source_block_checks_nothing(tmp_path, asked):
    refs = ["docs/fehlt.md", "bd:9"]
    assert _findings(tmp_path, refs, "implement") == []
    assert asked == []


@pytest.mark.parametrize(("ref", "expected"), [
    ("bd:7", "a-b-7"), ("bd:c-7#x", "c-7"), ("docs/a", None),
    ("bd:", None), ("bd:7 x", None),
])
def test_bead_ref_id(ref, expected):
    assert bead_ref_id(ref, "a-b-1") == expected


@pytest.mark.parametrize(("stdout", "code", "expected"), [
    ('[{"id": "x-12"}]', 0, True),
    ('[{"id": "x-123"}]', 0, False),
    (NOT_FOUND, 1, False),
])
def test_bead_exists(tmp_path, monkeypatch, stdout, code, expected):
    BdScript(tmp_path, stdout=stdout, returncode=code).install(
        monkeypatch
    )
    assert bead_exists("x-12", tmp_path) is expected


@pytest.mark.parametrize(("stdout", "code"), [
    ("kein JSON", 0), ("[]", 0), ('[{"title": "ohne id"}]', 0),
    ('{"error": "anderes"}', 1),
])
def test_other_bd_answers_stay_read_errors(
    tmp_path, monkeypatch, stdout, code,
):
    BdScript(tmp_path, stdout=stdout, returncode=code).install(
        monkeypatch
    )
    with pytest.raises(BeadsReadError) as caught:
        bead_exists("x-12", tmp_path)
    assert not isinstance(caught.value, BeadNotFoundError)


def test_not_found_keeps_its_message(tmp_path, monkeypatch):
    BdScript(tmp_path, stdout=NOT_FOUND, returncode=1).install(
        monkeypatch
    )
    message = "Bead x-1 nicht gefunden"
    with pytest.raises(BeadNotFoundError, match=message):
        read_issue("x-1", tmp_path)
