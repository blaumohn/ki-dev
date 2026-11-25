"""Arbeitsordner und Mock-Profil für Läufe des Beispielpakets reihe."""

import json
import shutil
from pathlib import Path

import pytest
from plumbum import local

from ki_dev.cli import main
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.run_store import RunStore
from ki_dev.runner import cli

ROOT = Path(__file__).resolve().parents[1]
PASS = json.dumps({"event": "PASS"})


@pytest.fixture(name="series")
def series_fixture(tmp_path, monkeypatch):
    package = tmp_path / "reihe"
    shutil.copytree(ROOT / "workflows/reihe", package)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("KI_DEV_FLOW_PATH", str(package))
    issue = BeadInput(
        id="x-1", title="Reihe", description="Name finden."
    )
    monkeypatch.setattr(cli, "read_issue", lambda *_: issue)
    monkeypatch.setattr(cli, "_finalizer", lambda _: None)
    workdir = tmp_path / "data"
    workdir.mkdir()
    git = local["git"]
    git.run(("init", "-q"), cwd=workdir, timeout=10)
    git.run(
        (
            "-c", "user.name=Test",
            "-c", "user.email=test@example.invalid",
            "commit", "--allow-empty", "-qm", "Basis",
        ),
        cwd=workdir, timeout=10,
    )
    (workdir / "auftrag.md").write_text("Name finden.", "utf-8")
    (workdir / "packages").mkdir()
    for name in "abc":
        (workdir / f"packages/{name}.json").write_text("{}", "utf-8")
    return workdir, RunStore(tmp_path / "runs", "reihe"), package


def invoke_series(capsys, store, *args, code=0):
    with pytest.raises(SystemExit) as raised:
        main(["-f", "reihe", *args, "--runs-dir", str(store.root)])
    out, err = capsys.readouterr()
    assert raised.value.code == code, (out, err)
    return out, err


def answer(name):
    return json.dumps({"event": "submitted", "answer": {"name": name}})


def rejection(*packages):
    """Review-Antwort, die die genannten Pakete ablehnt."""
    return json.dumps({"event": "rejected", "findings": [
        {"package": f"packages/{key}.json", "reason": f"{key} falsch"}
        for key in packages
    ]})


def series_profile(workdir, answers, *, reviews=(PASS,), **limits):
    path = workdir.parent / "profile.toml"
    limit = "".join(
        f"{key} = {value}\n" for key, value in limits.items()
    )
    limit = f"[limits]\n{limit}" if limit else ""
    path.write_text(
        f'workdir = {json.dumps(str(workdir))}\n'
        'access_profile = "read"\n'
        f'{limit}[worker]\nexecutor = "mock"\n'
        f'answers = {json.dumps(list(map(answer, answers)))}\n'
        f'[review]\nexecutor = "mock"\n'
        f'answers = {json.dumps(list(reviews))}\n'
        f'[finalization]\ntarget_workdir = {json.dumps(str(workdir))}\n'
        'target_ref = "HEAD"\ncommit_message = "Ergebnis"\n',
        "utf-8",
    )
    return path


def start_series(capsys, series, answers, *, code=0, **profile):
    workdir, store, _ = series
    path = series_profile(workdir, answers, **profile)
    return invoke_series(
        capsys, store, "start", "x-1", "--run-id", store.run_id,
        "--profile", str(path), code=code,
    )


def set_params(profile, op, assignments):
    with profile.open("a", encoding="utf-8") as handle:
        handle.write(f"[params.{op}]\n{assignments}\n")


def result(workdir, name):
    return json.loads(
        result_path(workdir, name).read_text(encoding="utf-8")
    )


def result_path(workdir, name):
    return workdir / f"results/accepted/packages/{name}.json.json"


def summary(workdir):
    path = workdir / "results/summary.json"
    return json.loads(path.read_text(encoding="utf-8"))
