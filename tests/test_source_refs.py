"""Quellenverweise der Übergabe: Transkriptdatei und Zeilen statt
Umschreibung (Baustein ``source_refs``)."""

from __future__ import annotations

import json
from functools import partial
from pathlib import Path, PurePath
from unittest.mock import Mock

import pytest

from ki_dev.adapter.executors import codex_transcript
from ki_dev.flow.model import load_flow
from ki_dev.handoff.executor_text import handoff_text
from ki_dev.handoff.package import load_package_ops
from ki_dev.handoff.rendering import Rendering
from ki_dev.handoff.turn import hand_over
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.context.beads_reader import BeadsReadError
from ki_dev.ops.context.blocks import state_turn
from ki_dev.ops.context.checks import CheckList
from ki_dev.ops.context.guidelines import GuidelineSection
from ki_dev.ops.context.source_bead import SourceBead
from ki_dev.ops.context.source_refs import (
    ResolvedRef,
    ref_line,
    resolve_refs,
    source_resolver,
)
from ki_dev.ops.context.turn_input import MissingTurnData, TurnInput
from ki_dev.runner.handoff import Handoff
from ki_dev.session_snapshot_store import store_snapshot
from ki_dev.transcript_files import session_snapshots
from ki_dev.xdg_paths import CONTAINER_TRANSCRIPTS, transcripts_dir
from tests.codex_session_fixtures import dialog, jsonl, session_meta
from tests.fake_bd_command import BdScript
from tests.test_subagent_lock import _roles as profile_executors

SID = "0199aaaa-bbbb-cccc-dddd-eeeeffff0001"
SESSION = SID[:8]
OWN = "x-1"
BASE = PurePath("/empfaenger/transcripts")
NOT_FOUND = json.dumps(
    {"error": "no issues found matching the provided IDs"}
)


def transcript(pairs: int = 2):
    meta = session_meta(SID, "2026-10-02T14:05:00Z")
    data = jsonl([meta, *dialog(pairs)]).encode("utf-8")
    return codex_transcript.transcript_from_bytes(SID, data)


def key_of(stored) -> str:
    return (
        f"{stored.agent}:{SESSION}:{stored.source_digest}:"
        f"{stored.parser_version}"
    )


def source(key: str | None = None, session: str | None = SESSION):
    return SourceBead("quelle", session, key)


def resolve(directory: Path, *refs: str, sources=None):
    known = {"x-k7qz": source()} if sources is None else sources
    issue = BeadInput(id=OWN, source_refs=list(refs))
    return resolve_refs(
        issue,
        read_source=known.get,
        snapshots=partial(session_snapshots, directory),
        display_base=BASE,
    )


def line_count(path: Path) -> int:
    return len(path.read_text(encoding="utf-8").splitlines())


# --- Auflösung (Kriterien 1 bis 11) -----------------------------------


def test_lines_of_a_session_source_show_path_and_file_lines(tmp_path):
    path = store_snapshot(transcript(), "Planung", tmp_path)

    [resolved] = resolve(tmp_path, "bd:k7qz#L2-L3")

    assert resolved == ResolvedRef(
        "bd:k7qz#L2-L3", BASE / path.name, (2, 3)
    )
    assert ref_line(resolved) == (
        f"bd:k7qz#L2-L3: {BASE / path.name}, Dateizeilen 2–3 "
        "(Zeile 1 ist die Kopfzeile)"
    )


def test_single_line_and_whole_file_are_shown(tmp_path):
    path = store_snapshot(transcript(), None, tmp_path)

    single, whole = resolve(tmp_path, "bd:k7qz#L4", "bd:k7qz")

    assert ref_line(single) == (
        f"bd:k7qz#L4: {BASE / path.name}, Dateizeile 4 "
        "(Zeile 1 ist die Kopfzeile)"
    )
    assert ref_line(whole) == (
        f"bd:k7qz: {BASE / path.name} (ganze Datei)"
    )


def test_file_is_found_by_session_id_not_by_herkunft(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    transcripts = transcripts_dir()
    path = store_snapshot(transcript(), "Planung", transcripts)
    bead = {
        "id": "x-k7qz",
        "title": "Quelle",
        "issue_type": "quelle",
        "external_ref": SESSION,
        "description": "Herkunft: ~/.claude/projects/alt/weg.jsonl",
    }
    _bd(tmp_path, monkeypatch, graph={"x-k7qz": bead})
    resolver = source_resolver(tmp_path, transcripts)

    [resolved] = resolver(
        BeadInput(id=OWN, source_refs=["bd:k7qz#L2-L3"]), BASE
    )

    assert resolved.path == BASE / path.name


def test_source_key_selects_the_matching_snapshot(tmp_path):
    old = transcript(2)
    store_snapshot(old, "T", tmp_path)
    new = transcript(3)
    chosen = store_snapshot(new, "T", tmp_path)

    [resolved] = resolve(
        tmp_path, "bd:k7qz#L2-L3",
        sources={"x-k7qz": source(key_of(new))},
    )

    assert resolved.path == BASE / chosen.name
    assert resolved.problem is None


@pytest.mark.parametrize("folder", ["leer", "fehlt"])
def test_missing_transcript_is_unresolvable_without_path(
    tmp_path, folder
):
    directory = tmp_path / folder
    if folder == "leer":
        directory.mkdir()

    [resolved] = resolve(directory, "bd:k7qz#L2-L3")

    assert resolved.path is None
    assert ref_line(resolved) == (
        "bd:k7qz#L2-L3: nicht auflösbar "
        f"(keine Transkriptdatei zur Sitzung {SESSION})"
    )


def test_several_snapshots_without_key_are_ambiguous(tmp_path):
    store_snapshot(transcript(2), "T", tmp_path)
    store_snapshot(transcript(3), "T", tmp_path)
    [resolved] = resolve(tmp_path, "bd:k7qz#L2-L3")
    assert resolved.path is None
    assert resolved.problem == "mehrdeutig (2 Dateien)"


def test_key_without_matching_snapshot_is_unresolvable(tmp_path):
    store_snapshot(transcript(2), "T", tmp_path)
    other = transcript(3)

    [resolved] = resolve(
        tmp_path, "bd:k7qz#L2-L3",
        sources={"x-k7qz": source(key_of(other))},
    )

    assert resolved.path is None
    assert resolved.problem == "Stand aus source_key fehlt"


@pytest.mark.parametrize(
    "key",
    ["", "codex:0199aaaa:abc:1", "codex:0199aaaa:" + "a" * 64,
     "codex::" + "a" * 64 + ":1"],
)
def test_invalid_key_is_unresolvable_even_with_one_snapshot(
    tmp_path, key
):
    store_snapshot(transcript(), "T", tmp_path)

    [resolved] = resolve(
        tmp_path, "bd:k7qz#L2-L3", sources={"x-k7qz": source(key)}
    )

    assert resolved.path is None
    assert resolved.problem == "source_key ungültig"


def test_source_bead_unknown_to_bd_is_unresolvable(tmp_path):
    store_snapshot(transcript(), "T", tmp_path)
    [resolved] = resolve(tmp_path, "bd:k7qz#L2-L3", sources={})
    assert ref_line(resolved) == (
        "bd:k7qz#L2-L3: nicht auflösbar (Quellen-Bead fehlt)"
    )


@pytest.mark.parametrize("anchor", ["L0-L2", "L3-L2", "L2-L99", "L99"])
def test_lines_outside_the_snapshot_are_unresolvable(tmp_path, anchor):
    path = store_snapshot(transcript(), "T", tmp_path)
    [resolved] = resolve(tmp_path, f"bd:k7qz#{anchor}")
    assert resolved.path is None
    assert resolved.problem == (
        f"Zeilen außerhalb (Datei hat {line_count(path)} Zeilen)"
    )


def test_last_line_of_the_snapshot_is_still_inside(tmp_path):
    last = line_count(store_snapshot(transcript(), "T", tmp_path))
    [resolved] = resolve(tmp_path, f"bd:k7qz#L{last}")
    assert resolved.lines == (last, last)


def _bd(tmp_path, monkeypatch, **state) -> None:
    home = tmp_path / "bd-home"
    home.mkdir()
    BdScript(home, **state).install(monkeypatch)


def test_real_reader_maps_not_found_to_missing_source(
    tmp_path, monkeypatch
):
    _bd(tmp_path, monkeypatch, stdout=NOT_FOUND, returncode=1)
    resolver = source_resolver(tmp_path, tmp_path / "transcripts")

    [resolved] = resolver(
        BeadInput(id=OWN, source_refs=["bd:k7qz#L2"]), BASE
    )

    assert resolved.problem == "Quellen-Bead fehlt"


def test_other_bead_for_a_short_form_counts_as_missing(
    tmp_path, monkeypatch
):
    # bd löst Kurzformen auf; ein anderer Bead ist nicht die Quelle
    # (wie bead_exists beim Start).
    other = {"id": "x-k7qzab", "issue_type": "quelle",
             "external_ref": SESSION}
    _bd(tmp_path, monkeypatch, stdout=json.dumps([other]))
    resolver = source_resolver(tmp_path, tmp_path / "transcripts")

    [resolved] = resolver(
        BeadInput(id=OWN, source_refs=["bd:k7qz#L2"]), BASE
    )

    assert resolved.problem == "Quellen-Bead fehlt"


def test_other_bd_failure_aborts_with_beads_read_error(
    tmp_path, monkeypatch
):
    _bd(tmp_path, monkeypatch, stdout="", returncode=3)
    resolver = source_resolver(tmp_path, tmp_path / "transcripts")

    with pytest.raises(BeadsReadError, match="Exit-Code 3"):
        resolver(BeadInput(id=OWN, source_refs=["bd:k7qz#L2"]), BASE)


@pytest.mark.parametrize(
    ("ref", "known"),
    [
        ("docs/a.md#L1-L2", {}),
        ("bd:y-k7qz#L1", {}),
        ("bd:k7qz#L2", {"x-k7qz": source(session=None)}),
        ("bd:k7qz#L2", {"x-k7qz": SourceBead("task", SESSION, None)}),
        ("bd:k7qz#abschnitt", {"x-k7qz": source()}),
        ("Freitext mit\nZeilenumbruch", {}),
    ],
)
def test_refs_without_session_appear_verbatim(tmp_path, ref, known):
    store_snapshot(transcript(), "T", tmp_path)
    [resolved] = resolve(tmp_path, ref, sources=known)
    assert resolved == ResolvedRef(ref)
    assert ref_line(resolved) == " ".join(ref.split())


# --- Baustein und Rendering (Kriterien 4, 12 bis 14) ------------------


def _write_subject(flow, issue, sources):
    return TurnInput(
        issue, flow, "materialize", relay=True, subagents_locked=False,
        guidelines=(GuidelineSection("q.yaml", "regel", "Regel"),),
        checks=CheckList("Profil", ()), sources=sources,
    )


def _issue(*refs: str) -> BeadInput:
    return BeadInput(
        id=OWN, title="T", description="D", source_refs=list(refs),
        model_tier="mittel",
    )


def test_block_without_resolved_sources_is_missing_turn_data():
    flow = load_flow("materialize")
    subject = _write_subject(flow, _issue("bd:k7qz#L2"), ())

    with pytest.raises(MissingTurnData, match="braucht sources"):
        hand_over(flow, state_turn(flow, "materialize"), subject)


def test_unresolvable_ref_still_yields_the_handoff(tmp_path):
    flow = load_flow("materialize")
    issue = _issue("bd:k7qz#L2-L3")
    sources = resolve(tmp_path / "fehlt", "bd:k7qz#L2-L3")

    text = hand_over(
        flow, state_turn(flow, "materialize"),
        _write_subject(flow, issue, sources),
    )

    assert (
        "Quellenreferenzen:\n- bd:k7qz#L2-L3: nicht auflösbar "
        f"(keine Transkriptdatei zur Sitzung {SESSION})"
    ) in text


def _rendering(issue: BeadInput, transcripts: Path) -> Rendering:
    flow = load_flow("materialize")
    section = GuidelineSection("q.yaml", "regel", "Regel")
    known = {"x-k7qz": source()}
    return Rendering(
        lambda: issue, flow, load_package_ops(flow),
        lambda _turn, _issue: (section,),
        checks=CheckList("Profil", ()),
        resolve_sources=lambda bead, base: resolve_refs(
            bead, read_source=known.get,
            snapshots=partial(session_snapshots, transcripts),
            display_base=base,
        ),
    )


def _text_for(role: str, tmp_path: Path, *, container: bool) -> str:
    """Übergabe in materialize über den echten Weg des Laufs:
    Executor aus dem Profil, Empfängerort, Rendering."""
    flow = load_flow("materialize")
    transcripts = tmp_path / "transcripts"
    stored = store_snapshot(transcript(), "T", transcripts)
    agents = profile_executors(tmp_path)
    store = Mock()
    store.load_events.return_value = []
    text = handoff_text(
        _rendering(_issue("bd:k7qz#L2-L3"), transcripts),
        {"worker": agents[role]}, flow, store,
        Handoff("materialize", "a-1", {}), container=container,
    )
    return text.replace(stored.name, "SNAPSHOT")


def test_agent_in_container_run_sees_the_container_path(tmp_path):
    text = _text_for("claude", tmp_path, container=True)

    assert (
        f"- bd:k7qz#L2-L3: {CONTAINER_TRANSCRIPTS}/SNAPSHOT, "
        "Dateizeilen 2–3 (Zeile 1 ist die Kopfzeile)"
    ) in text


@pytest.mark.parametrize("relay", ["manual", "inbox"])
def test_relay_sees_the_host_path_even_in_container_run(
    tmp_path, monkeypatch, relay
):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))

    text = _text_for(relay, tmp_path, container=True)

    host = tmp_path / "data" / "ki-dev" / "transcripts"
    assert f"- bd:k7qz#L2-L3: {host}/SNAPSHOT, Dateizeilen 2–3" in text


def test_local_agent_sees_the_host_path(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))

    text = _text_for("codex", tmp_path, container=False)

    host = tmp_path / "data" / "ki-dev" / "transcripts"
    assert f"- bd:k7qz#L2-L3: {host}/SNAPSHOT" in text
