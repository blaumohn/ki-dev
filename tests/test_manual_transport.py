"""Transport der manuellen Adapter über Konsole und Inbox."""

from __future__ import annotations

import io

import pytest

from ki_dev.adapter import manual
from ki_dev.adapter.contract import AnswerPending, RunTask, WorkRequest
from ki_dev.adapter.manual import (
    Console,
    Inbox,
    ManualRelay,
    TransportReadError,
)
from ki_dev.adapter.registry import executor_specs

SPECS = executor_specs()


def _relay(console: Console) -> ManualRelay:
    return ManualRelay(console, "worker", SPECS["manual"])


def test_inbox_relay_uses_send(monkeypatch, tmp_path):
    calls = []
    original = manual.send

    def spy(transport, key, prompt):
        calls.append((transport, prompt))
        original(transport, key, prompt)

    monkeypatch.setattr(manual, "send", spy)

    task = RunTask(
        "run-1", "Auftrag", (), tmp_path, "write",
        acceptance_criteria=("K",),
    )
    inbox = Inbox(tmp_path / "inbox")
    relay = ManualRelay(inbox, "worker", SPECS["inbox"])
    with pytest.raises(AnswerPending):
        relay.work(WorkRequest(task, 1, "Bauauftrag", "a-1"))

    assert calls == [(inbox, "Bauauftrag")]


def test_console_writes_and_reads_bounded(tmp_path):
    written = []
    console = Console(written.append, lambda: io.BytesIO(b"abcdef"))
    manual.send(console, "k", "Eingabe")
    assert written == ["Eingabe"]
    assert console.receive("-", 3, "Antwort") == "abcd"
    path = tmp_path / "a.txt"
    path.write_text("äö", encoding="utf-8")
    assert console.receive(str(path), 10, "Antwort") == "äö"


def test_console_read_errors_name_the_input_not_its_text(tmp_path):
    console = Console(print, lambda: io.BytesIO(b"\xff"))
    with pytest.raises(TransportReadError, match="Antwort ist kein"):
        console.receive("-", 10, "Antwort")
    with pytest.raises(TransportReadError, match="nicht lesbar"):
        console.receive(str(tmp_path / "fehlt"), 10, "Antwort")


def _request(tmp_path):
    task = RunTask(
        "run-1", "Auftrag", (), tmp_path, "write",
        acceptance_criteria=("K",),
    )
    return WorkRequest(task, 1, "Bauauftrag", "a-1")


def test_console_relay_writes_prompt_and_reads_stdin(tmp_path):
    """Adapter manual mit Konsole: Eingabe auf stdout, Rahmen für den
    Menschen getrennt (stderr), Antwort von stdin."""
    written, notes = [], []
    console = Console(
        written.append, lambda: io.BytesIO(b"Gebaut."), notes.append
    )
    report = _relay(console).work(_request(tmp_path))
    assert report.summary == "Gebaut."
    assert written == ["Bauauftrag"]
    assert "Strg-D" in notes[-1]


def test_console_relay_halts_on_empty_answer(tmp_path):
    console = Console(print, lambda: io.BytesIO(b"  \n"))
    with pytest.raises(AnswerPending, match="resume"):
        _relay(console).work(_request(tmp_path))


def test_console_relay_rejects_overlong_answer(monkeypatch, tmp_path):
    monkeypatch.setattr(manual, "ANSWER_MAX_CHARS", 3)
    console = Console(print, lambda: io.BytesIO(b"abcdef"))
    with pytest.raises(TransportReadError, match="länger"):
        _relay(console).work(_request(tmp_path))


def test_inbox_answer_counts_only_when_not_blank(tmp_path):
    inbox = Inbox(tmp_path)
    assert inbox.receive("k") is None
    inbox.answer("k").write_text("  \n", encoding="utf-8")
    assert inbox.receive("k") is None
    inbox.answer("k").write_text("Antwort", encoding="utf-8")
    assert inbox.receive("k") == "Antwort"
