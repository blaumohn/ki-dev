"""Zeitgrenzen messen nur synthetische Codex-Sitzungen."""

from dataclasses import replace

import pytest

from ki_dev.adapter.executors import CodexCliAdapter, Effort
from ki_dev.adapter.executors.codex_rollout_usage import (
    new_exec_rollouts,
    session_total,
)
from ki_dev.adapter.executors.contract import (
    TurnBudget,
    TurnRequest,
    TurnResult,
    TurnStatus,
)
from ki_dev.usage import UsageStatus
from tests.codex_session_fixtures import (
    SECRET,
    exec_meta,
    jsonl,
    session_meta,
    token_count,
    write_session,
)


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    return tmp_path / ".codex/sessions"


def request(tmp_path, session_id=None):
    return TurnRequest(
        session_id, "Frage", "gpt", Effort.LOW, tmp_path,
        budget=TurnBudget(),
    )


def fake_runner(action, status=TurnStatus.TIMEOUT, stdout=""):
    def run(argv, **_kwargs):
        if "--version" in argv:
            return TurnResult(
                TurnStatus.OK, 0,
                f"codex-cli {CodexCliAdapter.cli_version_pin}",
                "", tuple(argv), 0.0,
            )
        action()
        return TurnResult(
            status, None, stdout, "", tuple(argv), 1.0,
            error="Zeitgrenze erreicht",
        )
    return run


def test_new_timeout_uses_last_total(root, tmp_path):
    # Vorhandene und neue interaktive Sitzungen sind keine Kandidaten.
    write_session(root, "old", [exec_meta("old")])

    def action():
        write_session(root, "interactive", [
            session_meta("interactive"),
        ])
        write_session(root, "new", [
            exec_meta("new"), token_count(1000, 800, 50),
            token_count(812000, 760000, 21000),
        ])

    result = CodexCliAdapter(runner=fake_runner(action)).send_turn(
        request(tmp_path)
    )
    assert result.status is TurnStatus.TIMEOUT
    assert result.error == "Zeitgrenze erreicht"
    assert result.session_id == "new"
    assert result.usage == {
        "input_tokens": 52000, "cache_read_input_tokens": 760000,
        "cache_creation_input_tokens": 0, "output_tokens": 21000,
    }
    assert result.usage_event.status is UsageStatus.MEASURED
    assert result.usage_event.session_id == "new"
    assert result.usage_event.source == "codex_rollout"


def test_resume_timeout_uses_delta(root, tmp_path):
    path = write_session(root, "resume", [
        exec_meta("resume"), token_count(1000, 800, 50),
    ])

    def action():
        with path.open("a") as handle:
            handle.write(jsonl([token_count(3000, 2500, 90)]))

    result = CodexCliAdapter(runner=fake_runner(action)).send_turn(
        request(tmp_path, "resume")
    )
    assert result.usage == {
        "input_tokens": 300, "cache_read_input_tokens": 1700,
        "cache_creation_input_tokens": 0, "output_tokens": 40,
    }
    assert result.usage_event.session_id == "resume"


@pytest.mark.parametrize("count", [0, 2])
def test_no_unique_rollout_is_unknown(root, tmp_path, count):
    def action():
        for index in range(count):
            sid = f"new-{index}"
            write_session(root, sid, [
                exec_meta(sid), token_count(100, 80, 5),
            ])

    result = CodexCliAdapter(runner=fake_runner(action)).send_turn(
        request(tmp_path)
    )
    assert result.usage is result.usage_event is None
    assert f"{count} neue codex_exec-Rollouts" in result.error
    assert "Zeitgrenze erreicht" in result.error


@pytest.mark.parametrize("problem, reason", [
    ("missing", "ohne token_count"),
    ("corrupt", "Zeile 2"),
    ("type", "Zeile 2"),
    ("counter", "Zeile 2"),
    ("negative", "negatives Verbrauchsdelta"),
    ("baseline", "baseline ohne token_count"),
])
def test_bad_rollout_is_unknown(root, tmp_path, problem, reason):
    resume = problem in ("negative", "baseline")
    if resume:
        rows = [exec_meta("new")]
        if problem == "negative":
            rows.append(token_count(1000, 800, 50))
        write_session(root, "new", rows)

    def action():
        rows = [exec_meta("new")]
        if problem != "missing":
            rows.append(token_count(100, 80, 5))
        path = write_session(root, "new", rows)
        if problem in ("corrupt", "type", "counter"):
            bad = {
                "corrupt": SECRET,
                "type": jsonl([SECRET]),
                "counter": jsonl([token_count(SECRET, 0, 0)]),
            }[problem]
            path.write_text(jsonl(rows[:1]) + bad)

    result = CodexCliAdapter(runner=fake_runner(action)).send_turn(
        request(tmp_path, "new" if resume else None)
    )
    assert result.status is TurnStatus.TIMEOUT
    assert result.usage is result.usage_event is None
    assert reason in result.error
    assert SECRET not in result.error


def test_nonzero_does_not_read_new_rollout(root, tmp_path):
    def action():
        path = write_session(root, "new", [exec_meta("new")])
        path.write_text(SECRET)

    result = CodexCliAdapter(runner=fake_runner(
        action, TurnStatus.NONZERO_EXIT
    )).send_turn(request(tmp_path))
    assert result.status is TurnStatus.NONZERO_EXIT
    assert result.usage is None
    assert result.error == "Zeitgrenze erreicht"


def test_timeout_keeps_cli_usage(root, tmp_path):
    output = jsonl([{
        "type": "turn.completed",
        "usage": {
            "input_tokens": 100, "cached_input_tokens": 80,
            "output_tokens": 5,
        },
    }])
    result = CodexCliAdapter(runner=fake_runner(
        lambda: None, stdout=output
    )).send_turn(request(tmp_path))
    assert result.usage["input_tokens"] == 20
    assert result.usage_event.source == "cli_turn_completed"


def test_reader_errors_have_line_numbers(root):
    path = write_session(root, "new", [exec_meta("new"), SECRET])
    with pytest.raises(ValueError, match="Zeile 2") as error:
        session_total(path)
    assert SECRET not in str(error.value)
    assert new_exec_rollouts(root, {path}) == []


def test_unbudgeted_resume_does_not_read_rollouts(root, tmp_path):
    write_session(root, "new", [SECRET])
    adapter = CodexCliAdapter(runner=fake_runner(lambda: None))
    result = adapter.send_turn(
        replace(request(tmp_path, "new"), budget=None)
    )
    assert result.usage is None


def test_timeout_preserves_deadline_with_cli_failure(root, tmp_path):
    def action():
        write_session(root, "new", [
            exec_meta("new"), token_count(100, 80, 5),
        ])

    output = jsonl([{"type": "turn.failed", "error": "Abbruch"}])
    result = CodexCliAdapter(runner=fake_runner(
        action, stdout=output
    )).send_turn(request(tmp_path))
    assert result.usage is not None
    assert "Zeitgrenze erreicht" in result.error


def test_invalid_encoding_does_not_expose_raw_bytes(root, tmp_path):
    def action():
        path = write_session(root, "new", [exec_meta("new")])
        with path.open("ab") as handle:
            handle.write(b'"private-\xff"\n')

    result = CodexCliAdapter(runner=fake_runner(action)).send_turn(
        request(tmp_path)
    )
    assert result.usage is None
    assert "Zeile 2" in result.error
    assert "private" not in result.error


@pytest.mark.parametrize("baseline", ["valid", "corrupt", "missing"])
def test_nonzero_resume_ignores_rollout_usage_and_baseline_errors(
    root, tmp_path, baseline, monkeypatch
):
    from ki_dev.adapter.executors import codex_cli

    if baseline != "missing":
        rows = [exec_meta("resume"), token_count(1000, 800, 50)]
        path = write_session(root, "resume", rows)
        if baseline == "corrupt":
            path.write_text(SECRET)
    reads = []

    def read_total(path):
        reads.append(path)
        return session_total(path)

    monkeypatch.setattr(codex_cli, "session_total", read_total)
    turns = []
    raw = TurnResult(
        TurnStatus.NONZERO_EXIT, 23, "", "CLI stderr", (), 1.0,
        error="CLI fehlgeschlagen",
    )

    def run(argv, **kwargs):
        if "--version" in argv:
            return fake_runner(lambda: None)(argv, **kwargs)
        turns.append(True)
        write_session(root, "resume", [
            exec_meta("resume"), token_count(3000, 2500, 90),
        ])
        return raw

    result = CodexCliAdapter(runner=run).send_turn(
        request(tmp_path, "resume")
    )
    assert turns == [True]
    assert len(reads) == (0 if baseline == "missing" else 1)
    assert result == replace(raw, session_id="resume")
    assert result.usage is result.usage_event is None
