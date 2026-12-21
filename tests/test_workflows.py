"""Beispielpakete unter ``workflows/`` (ki-dev-ablauf-sd2d.20.1)."""

import json
import shutil

import pytest

from ki_dev.adapter.executors import (
    Access,
    Effort,
    TurnResult,
    TurnStatus,
)
from ki_dev.cli import main
from ki_dev.flow_ops.reihe import take
from ki_dev.handoff.package_functions import Context
from ki_dev.runner import cli
from tests.agent_session_factory import agent_session
from tests.executor_specs import BOOKED
from tests.series_fixtures import (
    PASS,
    ROOT,
    answer,
    invoke_series,
    result,
    result_path,
    series_fixture,  # noqa: F401
    series_profile,
    set_params,
    start_series,
    summary,
)

PACKAGES = (
    "abflachung", "blindtest", "implement_recheck", "kurz", "reihe",
    "schichten", "umgebung",
)


@pytest.mark.parametrize("name", PACKAGES)
def test_package_loads_alone_by_name(
    name, tmp_path, monkeypatch, capsys,
):
    # Die Kopie belegt, dass der Ordner in sich vollständig ist.
    package = tmp_path / name
    shutil.copytree(ROOT / "workflows" / name, package)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("KI_DEV_FLOW_PATH", str(package))

    with pytest.raises(SystemExit) as raised:
        main(["-f", name, "--help"])

    out, err = capsys.readouterr()
    assert raised.value.code == 0, err
    assert str(package / f"{name}.toml") in err
    assert "start" in out


@pytest.mark.parametrize("name", PACKAGES)
def test_package_loads_from_relative_search_path(
    name, monkeypatch, capsys,
):
    monkeypatch.chdir(ROOT)
    monkeypatch.setenv("KI_DEV_FLOW_PATH", f"workflows/{name}")

    with pytest.raises(SystemExit) as raised:
        main(["-f", name, "--help"])

    out, err = capsys.readouterr()
    assert raised.value.code == 0, err
    assert f"workflows/{name}/{name}.toml" in err
    assert "start" in out


def test_series_publishes_three_results(capsys, series):
    workdir, _, _ = series
    out, _ = start_series(capsys, series, ["A", "B", "C"])
    assert json.loads(out)["status"] == "finished"
    for key in "abc":
        assert result(workdir, key) == {"name": key.upper()}


def test_series_glob_excludes_published_results(capsys, series):
    workdir, store, _ = series
    profile = series_profile(workdir, ["A", "B", "C"])
    set_params(profile, "take", 'pakete = "**/*.json"')
    out, _ = invoke_series(
        capsys, store, "start", "x-1", "--run-id", store.run_id,
        "--profile", str(profile),
    )
    status = json.loads(out)
    assert status["status"] == "finished"
    assert status["usage"]["calls"] == 4
    assert status["params"] == {"take": {"pakete": "**/*.json"}}


class _SeriesAgent:
    locks_subagents = False
    answer_schema_cached = False

    def __init__(self):
        self.requests = []
        self.answers = iter([*map(answer, ["", "A", "B", "C"]), PASS])

    def send_turn(self, request):
        self.requests.append(request)
        return TurnResult(
            TurnStatus.OK, 0, next(self.answers), "", (), 0.0,
            session_id=f"session-{len(self.requests)}",
            usage={
                "input_tokens": len(self.requests),
                "output_tokens": 1,
                "cache_creation_input_tokens": 0,
                "cache_read_input_tokens": 8,
            },
        )


def test_series_retries_in_fresh_session_and_reports_tokens(
    capsys, series, monkeypatch,
):
    _, store, _ = series
    inner = _SeriesAgent()
    agent = agent_session(
        inner, "bestehend", "m", Effort.LOW, spec=BOOKED
    )
    monkeypatch.setattr(
        cli, "executors",
        lambda *_args, **_kw: {"worker": agent, "review": agent},
    )
    out, _ = start_series(capsys, series, [])
    assert json.loads(out)["status"] == "finished"
    assert [r.session_id for r in inner.requests] == [None] * 5
    first, second, third, *_ = inner.requests
    assert first.access == Access.READ
    assert "packages/a.json" in first.message
    assert "packages/a.json" in second.message
    assert "Das Feld name braucht einen Text." in second.message
    assert "Prüfmeldung" not in third.message
    history, _ = invoke_series(capsys, store, "history", store.run_id)
    assert "packages/a.json: 5 frische Tokens" in history
    assert "packages/b.json: 4 frische Tokens" in history
    assert "packages/c.json: 5 frische Tokens" in history


@pytest.mark.parametrize(
    ("decision", "legacy_data"),
    [("skip", False), ("retry", False), ("retry", True)],
)
def test_series_halt_and_resume(capsys, series, decision, legacy_data):
    workdir, store, _ = series
    remaining = ["C"] if decision == "skip" else ["", "B", "C"]
    out, _ = start_series(
        capsys, series, ["A", "", "", *remaining], max_agent_calls=10,
    )
    status = json.loads(out)
    assert status["status"] == "paused_interactive"
    assert status["reason"] == (
        "packages/b.json: Das Feld name braucht einen Text."
    )
    assert set(status["answers"]) == {"skip", "retry"}
    accepted = result_path(workdir, "a")
    original = accepted.stat().st_ino
    assert not result_path(workdir, "b").exists()
    assert not result_path(workdir, "c").exists()

    if legacy_data:
        record = store.load_record()
        del record["data"]["package_text"]
        del record["data"]["assignment_text"]
        store.save_record(record)

    out, _ = invoke_series(
        capsys, store, "resume", store.run_id,
        "--answer", json.dumps({"event": decision}),
    )
    assert json.loads(out)["status"] == "finished", out
    assert accepted.stat().st_ino == original
    assert result_path(workdir, "b").is_file() == (decision == "retry")
    assert result(workdir, "c") == {"name": "C"}
    merged = summary(workdir)
    assert set(merged["skipped"]) == (
        {"packages/b.json"} if decision == "skip" else set()
    )
    assert merged["results"]["packages/a.json"] == {"name": "A"}
    assert merged["results"]["packages/c.json"] == {"name": "C"}


def test_series_step_limit_from_profile(capsys, series):
    workdir, store, _ = series
    answers = ["A", "B", "C"]
    _, err = start_series(capsys, series, answers, max_steps=4, code=2)
    assert "Technische Schrittgrenze erreicht" in err
    assert store.load_record()["revision"] == 4
    assert result_path(workdir, "a").is_file()
    assert not result_path(workdir, "b").exists()

    out, _ = invoke_series(
        capsys, store, "resume", store.run_id,
        "--profile",
        str(series_profile(workdir, answers, max_steps=50)),
    )
    assert json.loads(out)["status"] == "finished"
    assert result(workdir, "b") == {"name": "B"}


@pytest.mark.parametrize("legacy_steps", [4, None])
def test_series_resumes_with_stored_step_limit(
    capsys, series, legacy_steps,
):
    workdir, store, _ = series
    start_series(capsys, series, ["A", "B", "C"], max_steps=4, code=2)
    record = store.load_record()
    del record["limits"]["run"]["max_steps"]
    if legacy_steps is not None:
        record["max_steps"] = legacy_steps
    store.save_record(record)

    _, err = invoke_series(
        capsys, store, "resume", store.run_id, code=2,
    )
    assert not result_path(workdir, "b").exists()
    record = store.load_record()
    if legacy_steps is None:
        assert "record.limits.run.max_steps" in err
    else:
        assert "Technische Schrittgrenze erreicht" in err
        assert record["limits"]["run"]["max_steps"] == legacy_steps
        assert "max_steps" not in record


@pytest.mark.parametrize(
    ("assignment", "reason"),
    [
        ("versuche = 0", "op.take.params.versuche"),
        ('pakete = ""', "op.take.params.pakete"),
        ("inline_chars = 0", "op.take.params.inline_chars"),
    ],
)
def test_series_rejects_invalid_take_params(
    capsys, series, assignment, reason,
):
    workdir, store, _ = series
    profile = series_profile(workdir, [])
    set_params(profile, "take", assignment)
    _, err = invoke_series(
        capsys, store, "start", "x-1", "--run-id", store.run_id,
        "--profile", str(profile), code=2,
    )
    assert reason in err
    assert not (store.run_dir / "calls").exists()
    assert not (workdir / "results").exists()


@pytest.mark.parametrize(
    "assignment", ['pakete = "../*.json"', 'auftrag = "/auftrag.md"'],
)
def test_series_rejects_configured_paths_outside_workdir(
    capsys, series, assignment,
):
    workdir, store, _ = series
    profile = series_profile(workdir, [])
    set_params(profile, "take", assignment)
    out, _ = invoke_series(
        capsys, store, "start", "x-1", "--run-id", store.run_id,
        "--profile", str(profile),
    )
    _assert_selection_failed(
        out, workdir, "Pfad muss im Arbeitsordner liegen",
    )


def test_series_rejects_package_symlink_outside_workdir(capsys, series):
    workdir, _, _ = series
    outside = workdir.parent / "outside.json"
    outside.write_text("{}", encoding="utf-8")
    (workdir / "packages" / "0.json").symlink_to(outside)
    out, _ = start_series(capsys, series, [])
    _assert_selection_failed(
        out, workdir, "Pfad muss im Arbeitsordner liegen",
    )


def test_series_requires_assignment_before_turn(capsys, series):
    workdir, _, _ = series
    (workdir / "auftrag.md").unlink()
    out, _ = start_series(capsys, series, [])
    _assert_selection_failed(
        out, workdir, "op.take.params.auftrag: Datei fehlt",
    )


@pytest.mark.parametrize("limit", [3, 2**63 - 1])
def test_take_returns_utf8_text(tmp_path, limit):
    package_text, assignment_text = "ä\r\n", "Öl\n"
    (tmp_path / "a.json").write_bytes(package_text.encode())
    (tmp_path / "auftrag.md").write_bytes(assignment_text.encode())
    ctx = Context(tmp_path, {"skipped": {}}, {
        "pakete": "*.json", "auftrag": "auftrag.md",
        "versuche": 2, "inline_chars": limit,
    })

    selected = take(ctx)

    assert selected["event"] == "selected"
    assert selected["package_text"] == package_text
    assert selected["assignment_text"] == assignment_text


@pytest.mark.parametrize("path", ["packages/a.json", "auftrag.md"])
def test_series_stops_when_a_file_exceeds_inline_chars(
    capsys, series, path,
):
    workdir, store, _ = series
    (workdir / "auftrag.md").write_text("", encoding="utf-8")
    (workdir / path).write_text("äöüß", encoding="utf-8")
    profile = series_profile(workdir, [])
    set_params(profile, "take", "inline_chars = 3")

    out, _ = invoke_series(
        capsys, store, "start", "x-1", "--run-id", store.run_id,
        "--profile", str(profile),
    )

    _assert_selection_failed(
        out, workdir, f"{path}: mehr als 3 Zeichen (inline_chars)",
    )


def _assert_selection_failed(out, workdir, reason):
    status = json.loads(out)
    assert status["status"] == "stopped"
    assert reason in status["reason"]
    assert status["usage"]["calls"] == 0
    assert not (workdir / "results").exists()


def test_series_rejects_failed_check_without_message(capsys, series):
    workdir, store, package = series
    ops = package / "reihe.py"
    imports = ops.read_text(encoding="utf-8").split("def check_name")[0]
    ops.write_text(
        imports + 'def check_name(ctx):\n    return "rejected"\n',
        encoding="utf-8",
    )
    _, err = start_series(capsys, series, ["A", "B"], code=2)
    assert "op.pruefen.output.meldung" in err
    assert not (workdir / "results").exists()
    attempts = store.run_dir / "mock" / "worker"
    assert len(list(attempts.glob("*.json"))) == 1


def test_series_requires_package_check_binding(capsys, series):
    _, _, package = series
    path = package / "reihe.toml"
    source = path.read_text("utf-8")
    start = source.index("[op.pruefen]")
    end = source.index("[op.take]")
    path.write_text(source[:start] + source[end:], "utf-8")
    _, err = start_series(capsys, series, [], code=2)
    assert (
        "reihe.toml: op.pruefen: Bindung der Paketprüfung fehlt" in err
    )
