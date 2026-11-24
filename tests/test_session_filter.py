"""Automatische Herkunft erkennen; echte Sitzungen sichtbar halten."""

import json
from pathlib import Path
from string import Template

import pytest

from ki_dev.session_filter import is_automatic_session
from tests import claude_session_fixtures as claude
from tests.codex_session_fixtures import session_meta, user

PROMPT = (
    "Bauauftrag fuer Lauf version-fix, Runde 1.\n"
    "Arbeitsverzeichnis: /tmp/tmp.example/app-work"
)
REVIEW_PROMPT = (
    "Schritt: review\nReviewziel: implement\nBead: test-1\n\nPrüfe."
)
EXAMPLE_WORKTREE = "/cache/ki-dev/beispiele/ki-dev.ABC123/app-work"


def classify(tmp_path, agent, rows, exclude=()):
    path = tmp_path / "session.jsonl"
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    return is_automatic_session(agent, path, exclude)


def sdk_input(prompt, **overrides):
    row = claude.human(prompt, turnOrigin="sdk", promptSource="sdk")
    del row["origin"]
    return row | overrides


@pytest.mark.parametrize("agent", ["codex", "claude"])
@pytest.mark.parametrize("review", [False, True])
def test_generated_prompt_is_recognized_in_both_providers(
    tmp_path, agent, review
):
    prompt = (
        PROMPT.replace("Bauauftrag", "Unabhaengiger Review")
        if review
        else PROMPT
    )
    row = (
        user(1, text=prompt)
        if agent == "codex"
        else claude.human(prompt)
    )
    assert classify(tmp_path, agent, [row])


@pytest.mark.parametrize(
    "prompt",
    [
        REVIEW_PROMPT,
        "Schritt: implement\nBead: test-1\n\nSetze um.",
        REVIEW_PROMPT.replace(
            "Schritt: review",
            "Empfänger: Review-Agent (bisherige, vom Schreibagenten "
            "getrennte Sitzung)",
        ),
    ],
)
def test_generated_claude_prompt_needs_sdk_origin(tmp_path, prompt):
    assert classify(tmp_path, "claude", [sdk_input(prompt)])
    assert not classify(tmp_path, "claude", [claude.human(prompt)])
    incomplete = sdk_input(prompt, promptSource="typed")
    assert not classify(tmp_path, "claude", [incomplete])


@pytest.mark.parametrize(
    "prompt",
    ["Schritt: review\nBead: test-1\n\n", "Antworte nur mit OK"],
)
def test_sdk_session_without_human_input_is_automatic(tmp_path, prompt):
    rows = claude.chain(
        [
            sdk_input(prompt),
            claude.reply(),
            sdk_input("Antworte strukturiert. run_id x"),
            claude.reply(),
        ]
    )
    assert classify(tmp_path, "claude", rows)


@pytest.mark.parametrize(
    "later", [claude.human("Nachfrage"), claude.queued("Nachfrage")]
)
def test_human_input_after_sdk_start_remains_visible(tmp_path, later):
    rows = claude.chain(
        [sdk_input("Antworte nur mit OK"), claude.reply(), later]
    )
    assert not classify(tmp_path, "claude", rows)


def test_technical_queued_command_keeps_sdk_session_automatic(
    tmp_path,
):
    rows = claude.chain(
        [
            sdk_input("Antworte nur mit OK"),
            claude.queued("Hinweis", kind="task-notification"),
            claude.reply(),
        ]
    )
    assert classify(tmp_path, "claude", rows)


def test_custom_phase_is_recognized(tmp_path):
    prompt = "Schritt: eigene_phase\nBead: test-1\n\nAuftrag."
    assert classify(tmp_path, "claude", [sdk_input(prompt)])


def test_review_templates_with_bead_are_recognized(tmp_path):
    templates = (
        Path(__file__).resolve().parents[1]
        / "src/ki_dev/flow/templates/review"
    )
    matched = []
    for path in sorted(templates.glob("*.txt")):
        content = path.read_text(encoding="utf-8")
        if "Bead: ${bead}" not in content.splitlines()[:3]:
            continue
        matched.append(path)
        prompt = Template(content).safe_substitute(bead="test-1")
        assert classify(tmp_path, "claude", [sdk_input(prompt)]), (
            path.name
        )
    assert matched


def test_sdk_start_is_automatic_in_any_worktree(tmp_path):
    prompt = "Bead: test-1\n\nBearbeite den Auftrag."
    for cwd in (EXAMPLE_WORKTREE, EXAMPLE_WORKTREE + "-alt"):
        entry = sdk_input(prompt, cwd=cwd)
        assert classify(tmp_path, "claude", [entry])
    human = claude.human(prompt, cwd=EXAMPLE_WORKTREE)
    assert not classify(tmp_path, "claude", [human])


@pytest.mark.parametrize(
    "cwd",
    [
        "/tmp/pytest-of-agent/pytest-1/repo",
        "/workspace/.local/var/readme-check/run-1/app",
        "/workspace/.local/var/readme-walkthrough/run-1/app",
    ],
)
def test_known_test_directories_are_excluded(tmp_path, cwd):
    meta = session_meta("id")
    meta["payload"]["cwd"] = cwd
    assert classify(tmp_path, "codex", [meta, user(1)])


def test_subagents_are_recognized_by_metadata(tmp_path):
    meta = session_meta("id")
    meta["payload"]["source"] = {"subagent": {"other": "guardian"}}
    assert classify(tmp_path, "codex", [meta])


@pytest.mark.parametrize(
    ("source", "automatic"), [("exec", True), ("cli", False)]
)
def test_codex_exec_start_decides_not_the_prompt(
    tmp_path, source, automatic
):
    meta = session_meta("id")
    meta["payload"].update(source=source, cwd="/tmp/tmp.example/app")
    rows = [meta, user(1, text="Antworte nur mit OK")]
    assert classify(tmp_path, "codex", rows) is automatic


def test_exec_in_a_later_payload_is_no_start_marker(tmp_path):
    later = {"type": "turn_context", "payload": {"source": "exec"}}
    assert not classify(
        tmp_path, "codex", [session_meta("id"), later, user(1)]
    )


def test_a_later_generated_prompt_does_not_hide_a_human_session(
    tmp_path,
):
    assert not classify(
        tmp_path, "codex", [user(1), user(2, text=PROMPT)]
    )


@pytest.mark.parametrize("content", ["{broken", "[]", "null", ""])
def test_unknown_and_damaged_records_remain_visible(tmp_path, content):
    path = tmp_path / "broken.jsonl"
    path.write_text(content)
    assert not is_automatic_session("codex", path, ())


@pytest.mark.parametrize(
    "damage", [b"{broken\n", b"[]\n", b"null\n", b"\xff\xfe\n"]
)
def test_damage_after_sdk_start_remains_visible(tmp_path, damage):
    path = tmp_path / "session.jsonl"
    start = claude.jsonl(claude.chain([sdk_input("Frage")]))
    path.write_bytes(start.encode() + damage)
    assert not is_automatic_session("claude", path, ())


def test_unreadable_source_remains_for_transcript_diagnostics(tmp_path):
    assert not is_automatic_session("claude", tmp_path / "missing", ())
