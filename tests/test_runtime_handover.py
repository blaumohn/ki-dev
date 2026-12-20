"""resume setzt einen Lauf in seiner Runtime-Version fort."""

import os
import subprocess
import sys
from pathlib import Path

import pytest
import typer

from ki_dev import cli as top
from ki_dev.flow.model import load_flow_file
from ki_dev.flow.package import find_flow
from ki_dev.run_store import RunStore
from ki_dev.runner import cli as runner_cli
from ki_dev.runtime_handover import RESUME_FLAGS
from tests.test_runtime_version import FIRST, SECOND, make_version

ROOT = Path(__file__).resolve().parents[1]
RUN = "run-1"


class Replaced(Exception):
    """Gefälschtes os.execv: Prozess wäre ersetzt worden."""


class FlowLoaded(Exception):
    """find_flow wurde aufgerufen."""


@pytest.fixture
def env(tmp_path, monkeypatch):
    """DATA in tmp_path, Prozess ohne Version, Aufrufe protokolliert."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("KI_DEV_FLOW_PATH", raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    monkeypatch.setattr(sys, "prefix", str(tmp_path / "plain/venv"))
    calls = {"execv": []}

    def execv(path, argv):
        calls["execv"].append((path, argv))
        raise Replaced

    monkeypatch.setattr(os, "execv", execv)
    return {
        "data": tmp_path / "xdg/ki-dev",
        "runs": tmp_path / "runs",
        "calls": calls,
    }


def fail_on_flow(monkeypatch):
    def find(*_args):
        raise FlowLoaded

    monkeypatch.setattr(top, "find_flow", find)


def record_resume(monkeypatch):
    seen = []

    def resume(flow, store, *_args, **_options):
        seen.append(store.run_id)
        return {"status": "awaiting_input"}

    monkeypatch.setattr(runner_cli, "resume_run", resume)
    return seen


def manifest(runs, manifest_data, run=RUN):
    RunStore(runs, run).initialize(manifest_data)


def main(capsys, *args):
    with pytest.raises(SystemExit) as raised:
        top.main(list(args))
    out, err = capsys.readouterr()
    return raised.value.code, out + err


def test_own_version_continues_and_loads_flow(env, capsys, monkeypatch):
    root = make_version(env["data"], FIRST)
    monkeypatch.setattr(sys, "prefix", str(root / "venv"))
    manifest(env["runs"], {"runtime": {"id": FIRST}})
    seen = record_resume(monkeypatch)
    code, _ = main(
        capsys, "-f", "implement", "resume", RUN,
        "--runs-dir", str(env["runs"]),
    )
    assert code == 0
    assert seen == [RUN]
    assert env["calls"]["execv"] == []


def test_other_version_replaces_process_before_flow(env, monkeypatch):
    root = make_version(env["data"], FIRST)
    manifest(env["runs"], {"runtime": {"id": FIRST}})
    fail_on_flow(monkeypatch)
    args = ["implement", "resume", RUN, "--runs-dir", str(env["runs"])]
    with pytest.raises(Replaced):
        top.main(["--file", *args])
    entry = str(root / "venv/bin/ki-dev")
    assert env["calls"]["execv"] == [(entry, [entry, "-f", *args])]


def test_real_process_starts_entry_of_run_version(tmp_path):
    data = tmp_path / "xdg/ki-dev"
    root = make_version(data, FIRST)
    out = tmp_path / "seen.txt"
    entry = root / "venv/bin/ki-dev"
    entry.parent.mkdir()
    entry.write_text(
        f'#!/bin/sh\n{{ pwd -P; printf "%s\\n" "$@"; }} > "{out}"\n'
    )
    entry.chmod(0o755)
    runs = tmp_path / "runs"
    manifest(runs, {"runtime": {"id": FIRST}})
    work = tmp_path / "work"
    work.mkdir()
    args = ["-f", "implement", "resume", RUN, "--runs-dir", str(runs)]
    environ = {
        **os.environ,
        "PYTHONPATH": str(ROOT / "src"),
        "XDG_DATA_HOME": str(tmp_path / "xdg"),
    }
    environ.pop("KI_DEV_FLOW_PATH", None)
    result = subprocess.run(
        [
            sys.executable, "-c",
            "from ki_dev.cli import main; main()", *args,
        ],
        cwd=work, env=environ, capture_output=True, text=True,
        timeout=120, check=False,
    )
    assert result.returncode == 0, result.stderr
    lines = out.read_text().splitlines()
    assert lines == [str(work.resolve()), *args]


def test_missing_version_aborts_with_way_out(env, capsys, monkeypatch):
    manifest(env["runs"], {"runtime": {"id": SECOND}})
    fail_on_flow(monkeypatch)
    code, output = main(
        capsys, "-f", "implement", "resume", RUN,
        "--runs-dir", str(env["runs"]),
    )
    assert code == 2
    text = " ".join(output.split())
    assert f"Lauf {RUN}" in text
    assert SECOND in text
    assert "neuen Lauf starten" in text
    assert "ki-dev -f implement start BEAD" in text
    assert str(env["data"] / "versions") in text


def test_failing_execv_aborts_with_system_error(
    env, capsys, monkeypatch,
):
    make_version(env["data"], FIRST)
    manifest(env["runs"], {"runtime": {"id": FIRST}})
    fail_on_flow(monkeypatch)

    def execv(_path, _argv):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(os, "execv", execv)
    code, output = main(
        capsys, "-f", "implement", "resume", RUN,
        "--runs-dir", str(env["runs"]),
    )
    assert code == 2
    text = " ".join(output.split())
    assert FIRST in text
    assert "lässt sich nicht starten: Permission denied" in text


def test_invalid_runtime_id_names_field_without_value(
    env, capsys, monkeypatch,
):
    manifest(env["runs"], {"runtime": {"id": "geheim-wert"}})
    fail_on_flow(monkeypatch)
    code, output = main(
        capsys, "-f", "implement", "resume", RUN,
        "--runs-dir", str(env["runs"]),
    )
    assert code == 2
    assert "manifest.json: runtime.id" in output
    assert "geheim-wert" not in output
    assert env["calls"]["execv"] == []


def test_missing_manifest_aborts_without_flow(env, capsys, monkeypatch):
    fail_on_flow(monkeypatch)
    code, output = main(
        capsys, "-f", "implement", "resume", RUN,
        "--runs-dir", str(env["runs"]),
    )
    assert code == 2
    assert "Laufnachweis fehlt" in output
    assert "manifest.json" in output


@pytest.mark.parametrize(
    "manifest_data", [{"runtime": None}, {}], ids=["null", "ohne-feld"],
)
def test_run_without_version_continues_here(
    env, capsys, monkeypatch, manifest_data,
):
    make_version(env["data"], FIRST)
    manifest(env["runs"], manifest_data)
    seen = record_resume(monkeypatch)
    code, _ = main(
        capsys, "-f", "implement", "resume", RUN,
        "--runs-dir", str(env["runs"]),
    )
    assert code == 0
    assert seen == [RUN]
    assert env["calls"]["execv"] == []


def test_run_without_version_ignores_invalid_own_marker(
    env, capsys, monkeypatch,
):
    own = env["data"].parent / "broken/venv"
    own.mkdir(parents=True)
    (own.parent / "runtime.json").write_text("{}")
    monkeypatch.setattr(sys, "prefix", str(own))
    manifest(env["runs"], {"runtime": None})
    seen = record_resume(monkeypatch)
    code, _ = main(
        capsys, "-f", "implement", "resume", RUN,
        "--runs-dir", str(env["runs"]),
    )
    assert code == 0
    assert seen == [RUN]


@pytest.mark.parametrize(
    "options",
    [
        ["--profile", "p"],
        ["--abandon-interrupted"],
        ["--answer", "-x"],
        ["--profile=p", "--"],
    ],
    ids=["mit-wert", "flag", "wert-mit-strich", "gleich-und-trenner"],
)
def test_run_is_found_behind_options(env, monkeypatch, options):
    root = make_version(env["data"], FIRST)
    manifest(env["runs"], {"runtime": {"id": FIRST}})
    fail_on_flow(monkeypatch)
    args = [
        "implement", "resume", "--runs-dir", str(env["runs"]),
        *options, RUN,
    ]
    with pytest.raises(Replaced):
        top.main(["-f", *args])
    entry = str(root / "venv/bin/ki-dev")
    assert env["calls"]["execv"] == [(entry, [entry, "-f", *args])]


@pytest.mark.parametrize("form", ["equals", "separate"])
def test_runs_dir_locates_manifest(env, capsys, monkeypatch, form):
    manifest(env["runs"], {"runtime": {"id": SECOND}})
    fail_on_flow(monkeypatch)
    runs = str(env["runs"])
    options = (
        [f"--runs-dir={runs}"] if form == "equals"
        else ["--runs-dir", runs]
    )
    code, output = main(
        capsys, "-f", "implement", "resume", RUN, *options,
    )
    assert code == 2
    assert SECOND in output


def test_last_runs_dir_wins(env, capsys, monkeypatch, tmp_path):
    manifest(env["runs"], {"runtime": {"id": SECOND}})
    fail_on_flow(monkeypatch)
    code, output = main(
        capsys, "-f", "implement", "resume", RUN,
        "--runs-dir", str(tmp_path / "leer"),
        "--runs-dir", str(env["runs"]),
    )
    assert code == 2
    assert SECOND in output


def test_resume_flags_match_real_command():
    path = find_flow("implement", ROOT, {})
    command = typer.main.get_command(
        runner_cli.commands(load_flow_file(path), path)
    )
    resume = command.commands["resume"]
    flags = {
        option
        for param in resume.params
        if getattr(param, "is_flag", False)
        for option in [*param.opts, *param.secondary_opts]
    }
    options = {
        option for param in resume.params for option in param.opts
    }
    assert flags - {"--help"} == RESUME_FLAGS
    assert "--runs-dir" in options


@pytest.mark.parametrize(
    "words",
    [
        ["start", "b1"],
        ["status", RUN],
        ["history", RUN],
        ["give-up", RUN],
        ["resume", "--help"],
        ["resume", "-h"],
        ["resume", "--help", RUN],
        ["resume"],
    ],
    ids=[
        "start", "status", "history", "give-up", "help", "h",
        "help-vor-run", "ohne-run",
    ],
)
def test_other_commands_never_hand_over(env, monkeypatch, words):
    make_version(env["data"], FIRST)
    manifest(env["runs"], {"runtime": {"id": FIRST}})
    fail_on_flow(monkeypatch)
    with pytest.raises(FlowLoaded):
        top.main([
            "-f", "implement", *words[:1],
            "--runs-dir", str(env["runs"]), *words[1:],
        ])
    assert env["calls"]["execv"] == []
