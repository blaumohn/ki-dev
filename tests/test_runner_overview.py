"""``ki-dev runs``: Übersicht über echte Läufe zweier Repos."""

import json
import shutil
from datetime import datetime, timedelta

import pytest
from typer.testing import CliRunner

from ki_dev.cli import app
from ki_dev.run_store import RunStore
from ki_dev.runner.call_ledger import CallLedger
from ki_dev.runner.history import status_document
from ki_dev.runner.overview import run_overview
from ki_dev.runner.protocol import RUN_DOC
from ki_dev.runner.run_row import ACTIVITY, activity
from tests.test_call_order import SESSION, call
from tests.test_runner_blocked_review_turn import _agents
from tests.test_runner_cli_package import profile, writing_mock
from tests.test_runner_cli_package import project as project_fixture
from tests.test_runner_cli_reconcile import aborted
from tests.test_runner_cli_resume import continued, start


def _finished(base, project, patch):
    writing_mock(patch)
    assert start(base, profile(base, project))["status"] == "finished"


def _halted_twice(base, project, patch):
    writing_mock(patch, metered=True)
    path = profile(base, project, bound=1)
    assert start(base, path)["status"] == "stopped"
    assert continued(base)[1]["status"] == "stopped"


def _build(tmp_path, monkeypatch, repo, scenario) -> RunStore:
    """Echten Lauf erzeugen und als Repo-Ordner unter die Wurzel
    legen."""
    base = tmp_path / "build" / repo
    base.mkdir(parents=True)
    with monkeypatch.context() as patch:
        # Der Start trägt base/runs ein; der Ordner zieht gleich um.
        patch.setenv("XDG_DATA_HOME", str(base / "data"))
        project = project_fixture.__wrapped__(base, patch)
        scenario(base, project, patch)
    target = tmp_path / "root" / repo
    target.parent.mkdir(exist_ok=True)
    shutil.move(base / "runs", target)
    return RunStore(target, "r7")


def _cli(tmp_path, *args):
    return CliRunner().invoke(
        app, ["runs", "--runs-root", str(tmp_path / "root"), *args],
    )


def _document(tmp_path, *args, exit_code=0):
    result = _cli(tmp_path, *args)
    assert result.exit_code == exit_code, result.output
    return json.loads(result.stdout)


def _last(store) -> datetime:
    return datetime.fromisoformat(store.load_events()[-1]["ts"])


def _overview(tmp_path, now, **options):
    return run_overview(
        tmp_path / "root", now=now,
        **{"days": 7, "activity": None, "stale_days": 2, **options},
    )


def _rewrite(path, change):
    value = json.loads(path.read_text())
    change(value)
    path.write_text(json.dumps(value))


def _rewrite_events(store, change):
    rows = store.load_events()
    for row in rows:
        change(row)
    (store.run_dir / "events.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in rows)
    )


def _age(store, days):
    def shift(row):
        moment = datetime.fromisoformat(row["ts"])
        row["ts"] = (moment - timedelta(days=days)).isoformat()

    _rewrite_events(store, shift)


def _drop_bead_id(store):
    _rewrite(store.record_path, lambda v: v["data"].pop("bead_id"))


def test_shows_runs_of_two_repos_like_status(tmp_path, monkeypatch):
    scenarios = {"repo-a": _finished, "repo-b": _halted_twice}
    stores = {
        repo: _build(tmp_path, monkeypatch, repo, scenario)
        for repo, scenario in scenarios.items()
    }
    document = _document(tmp_path)
    rows = {row["repo"]: row for row in document["runs"]}
    assert set(rows) == set(stores)
    assert [row["repo"] for row in document["runs"]] == [
        "repo-b", "repo-a",
    ]
    for repo, store in stores.items():
        row, status = rows[repo], status_document(store)
        assert row["run_id"] == "r7"
        assert row["flow"] == store.load_manifest()["package"]
        assert row["bead_id"] == "x-1"
        assert row["status"] == status["status"]
        assert row["state"] == status["state"]
        assert row["calls"] == status["usage"]["calls"]
        assert row["cost_usd"] == status["usage"]["cost_usd"]
        assert row["cost_complete"] is True
    assert rows["repo-a"]["halts"] == 0
    assert rows["repo-a"]["halted_since"] is None
    assert rows["repo-b"]["halts"] == 2
    assert document["unreadable"] == []
    assert document["totals"] == {
        "runs": 2,
        "calls": sum(row["calls"] for row in rows.values()),
        "cost_usd": sum(row["cost_usd"] for row in rows.values()),
        "cost_complete": True,
    }

    filtered = _document(tmp_path, "--activity", "halted")
    assert [row["repo"] for row in filtered["runs"]] == ["repo-b"]
    assert filtered["runs"][0]["activity"] == "halted"
    assert filtered["totals"]["runs"] == 1


def _blocked(base, project, patch):
    _agents(patch, [{"event": "blocked", "feedback": "fehlt"}], [])
    assert start(base, profile(base, project))["status"] == (
        "awaiting_input"
    )


def test_halt_awaiting_input_dates_from_its_event(
    tmp_path, monkeypatch,
):
    store = _build(tmp_path, monkeypatch, "repo-a", _blocked)
    halt, = [
        row for row in store.load_events()
        if row["region"] == "halt" and row["event"] == "answer_pending"
    ]
    row, = _document(tmp_path)["runs"]
    assert (row["status"], row["activity"]) == (
        "awaiting_input", "halted",
    )
    assert row["halts"] == 1
    assert row["halted_since"] == halt["ts"]


def test_aborted_run_is_halted_with_incomplete_cost(
    tmp_path, monkeypatch,
):
    _build(tmp_path, monkeypatch, "repo-a", _finished)
    store = _build(tmp_path, monkeypatch, "repo-b", aborted)
    assert store.load_record()["status"] == "running"
    document = _document(tmp_path)
    rows = {row["repo"]: row for row in document["runs"]}
    row = rows["repo-b"]
    assert (row["status"], row["activity"]) == ("aborted", "halted")
    assert row["halted_since"] == store.load_events()[-1]["ts"]
    assert row["cost_complete"] is False
    assert rows["repo-a"]["cost_complete"] is True
    assert document["totals"]["cost_complete"] is False


def test_running_run_with_writer_stays_running(tmp_path, monkeypatch):
    store = _build(tmp_path, monkeypatch, "repo-b", aborted)
    with store.acquire_writer():
        row, = _document(tmp_path)["runs"]
    assert (row["status"], row["activity"]) == ("running", "running")
    assert row["halted_since"] is None


def test_period_filters_runs_but_not_open_halts(tmp_path, monkeypatch):
    done = _build(tmp_path, monkeypatch, "repo-a", _finished)
    held = _build(tmp_path, monkeypatch, "repo-b", _halted_twice)
    _age(done, 20)
    now = _last(held) + timedelta(hours=1)
    document = _overview(tmp_path, now)
    assert [row["repo"] for row in document["runs"]] == ["repo-b"]
    assert document["stale_halts"] == []

    later = _last(held) + timedelta(days=10)
    document = _overview(tmp_path, later)
    assert document["runs"] == []
    stale, = document["stale_halts"]
    assert stale["repo"] == "repo-b"
    document = _overview(tmp_path, later, activity="finished")
    assert document["runs"] == []
    stale, = document["stale_halts"]
    assert stale["open_days"] >= 10
    assert stale == {
        "repo": "repo-b", "run_id": "r7",
        "flow": held.load_manifest()["package"], "bead_id": "x-1",
        "status": "stopped", "halted_since": stale["halted_since"],
        "open_days": stale["open_days"],
    }


def test_every_halt_state_has_one_activity():
    states = RUN_DOC["states"]["lauf"]["states"]["halt"]["states"]
    assert set(ACTIVITY) == {*states, "aborted"}
    assert set(ACTIVITY.values()) == {"running", "halted", "finished"}
    assert ACTIVITY["running"] == "running"
    assert ACTIVITY["finished"] == "finished"
    assert ACTIVITY["quota_waiting"] == "running"
    others = set(ACTIVITY) - {"running", "quota_waiting", "finished"}
    assert {activity(status) for status in others} == {"halted"}


def test_unknown_status_has_no_default_activity():
    with pytest.raises(ValueError, match="neu"):
        activity("neu")


def _state_number(store):
    _rewrite(store.record_path, lambda v: v.update(state=5))


def _no_package(store):
    _rewrite(store.manifest_path, lambda v: v.pop("package"))


def _unknown_status(store):
    _rewrite(store.record_path, lambda v: v.update(status="neu"))


def _no_events(store):
    (store.run_dir / "events.jsonl").unlink()


def _naive_time(store):
    _rewrite_events(
        store, lambda row: row.update(ts="2026-01-01T00:00:00"),
    )


def _broken_events(store):
    (store.run_dir / "events.jsonl").write_text("{\n")


def _events_folder(store):
    path = store.run_dir / "events.jsonl"
    path.unlink()
    path.mkdir()


def _no_halt_event(store):
    _rewrite(store.record_path, lambda v: v.update(status="stopped"))


def _event_without_target(store):
    _rewrite_events(store, lambda row: row.pop("target"))


@pytest.mark.parametrize(("damage", "expected"), [
    (_state_number, "record.state"),
    (_no_package, "manifest.package"),
    (_drop_bead_id, "record.data.bead_id"),
    (_unknown_status, "unbekannter Status: neu"),
    (_no_events, "kein Ereignis"),
    (_broken_events, "ungültiges JSON: events.jsonl"),
    (_events_folder, "nicht lesbar: events.jsonl"),
    (_no_halt_event, "ohne Halt-Ereignis"),
    (_event_without_target, "events.jsonl Zeile 1.target"),
])
def test_unreadable_run_is_named_and_others_shown(
    tmp_path, monkeypatch, damage, expected,
):
    _build(tmp_path, monkeypatch, "repo-a", _finished)
    damage(_build(tmp_path, monkeypatch, "repo-b", _finished))
    document = _document(tmp_path, exit_code=1)
    assert [row["repo"] for row in document["runs"]] == ["repo-a"]
    broken, = document["unreadable"]
    assert (broken["repo"], broken["run_id"]) == ("repo-b", "r7")
    assert expected in broken["message"]


def test_time_without_zone_names_line_and_field(tmp_path, monkeypatch):
    _naive_time(_build(tmp_path, monkeypatch, "repo-a", _finished))
    broken, = _document(tmp_path, exit_code=1)["unreadable"]
    assert "Zeile 1: Feld ts" in broken["message"]


def test_contradicting_usage_hides_session_and_amounts(
    tmp_path, monkeypatch,
):
    store = _build(tmp_path, monkeypatch, "repo-a", _finished)
    call(CallLedger(store), "op-00000090-aaaa", 2.32)
    call(CallLedger(store), "op-00000091-aaaa", 1.46, SESSION)
    result = _cli(tmp_path)
    assert result.exit_code == 1, result.output
    broken, = json.loads(result.stdout)["unreadable"]
    assert broken["message"] == "Verbrauchsnachweis widersprüchlich"
    for secret in (SESSION, "2.32", "1.46"):
        assert secret not in result.output


def test_old_unreadable_run_is_outside_the_period(
    tmp_path, monkeypatch,
):
    store = _build(tmp_path, monkeypatch, "repo-a", _finished)
    _drop_bead_id(store)
    _age(store, 30)
    assert _document(tmp_path)["unreadable"] == []
    # Die letzte lesbare Zeile zählt, nicht eine abgerissene danach.
    with (store.run_dir / "events.jsonl").open("a") as handle:
        handle.write('{"ts": ')
    assert _document(tmp_path)["unreadable"] == []
    broken, = _document(tmp_path, "--days", "60", exit_code=1)[
        "unreadable"
    ]
    assert broken["repo"] == "repo-a"


@pytest.mark.parametrize("damage", [_no_events, _naive_time])
def test_unreadable_run_without_time_always_appears(
    tmp_path, monkeypatch, damage,
):
    store = _build(tmp_path, monkeypatch, "repo-a", _finished)
    damage(store)
    later = datetime.fromisoformat("2999-01-01T00:00:00+00:00")
    broken, = _overview(tmp_path, later, days=1)["unreadable"]
    assert broken["repo"] == "repo-a"


def test_missing_root_exits_2_and_names_path(tmp_path):
    result = _cli(tmp_path)
    assert result.exit_code == 2
    assert str(tmp_path / "root") in result.stderr
    assert result.stdout == ""


def test_default_root_follows_state_home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    root = tmp_path / "ki-dev/runs"
    (root / "repo-a/manual-baselines").mkdir(parents=True)
    (root / "repo-a/.usage.lock").touch()
    result = CliRunner().invoke(app, ["runs"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == {
        "runs": [], "stale_halts": [], "unreadable": [],
        "totals": {
            "runs": 0, "calls": 0, "cost_usd": 0,
            "cost_complete": True,
        },
    }


@pytest.mark.parametrize(("args", "named"), [
    (("--days", "0"), "--days"),
    (("--stale-days", "0"), "--stale-days"),
    (("--activity", "aborted"), "--activity"),
])
def test_invalid_argument_exits_2(tmp_path, args, named):
    (tmp_path / "root").mkdir()
    result = _cli(tmp_path, *args)
    assert result.exit_code == 2
    assert named in result.stderr
    assert result.stdout == ""
