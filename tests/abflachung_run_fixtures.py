"""Lauf des Pakets abflachung mit echtem ki-dev: Arbeitsordner,
Profil mit Rolle abflachung und review, Ergebnisse der Operationen."""

from __future__ import annotations

import json

import pytest
from plumbum import local

from ki_dev.cli import main
from ki_dev.handoff import projection
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.git.finalizer import StaticFinalizer
from ki_dev.runner import cli
from tests.abflachung_fixtures import PACKAGE
from tests.series_fixtures import PASS


@pytest.fixture
def real(tmp_path, monkeypatch):
    """Arbeitsordner als Git-Repo und Lauf mit echtem ki-dev."""
    monkeypatch.setenv("KI_DEV_FLOW_PATH", str(PACKAGE))
    monkeypatch.chdir(tmp_path)
    issue = BeadInput(
        id="x-1",
        title="Abflachen",
        description="D",
        design="E",
        acceptance_criteria="1. Ergebnis",
    )
    monkeypatch.setattr(cli, "read_issue", lambda *_: issue)
    monkeypatch.setattr(projection, "read_issue", lambda *_: issue)
    monkeypatch.setattr(cli, "_finalizer", lambda _: StaticFinalizer())
    work = tmp_path / "work"
    work.mkdir()
    with local.cwd(work):
        for args in (
            ("init", "-q"),
            ("config", "user.name", "test"),
            ("config", "user.email", "test@example.invalid"),
            ("commit", "--allow-empty", "-qm", "Basis"),
        ):
            local["git"][args].run(retcode=0, timeout=10)
    return work


def start(
    capsys,
    tmp_path,
    work,
    snapshot,
    role=None,
    reviews=(PASS,),
    params="",
):
    """Lauf; ``role`` ist der Profilabschnitt der Rolle abflachung
    (Vorgabe Mock ohne Antworten), review ist ein Mock."""
    (work / "pyproject.toml").write_text(
        "[tool.ki-dev.handoff]\nbase_max_chars = 20000\n", "utf-8"
    )
    profile = tmp_path / "profil.toml"
    profile.write_text(
        f"workdir = {json.dumps(str(work))}\n"
        'access_profile = "write"\n'
        f"[params.inventory]\nsnapshot = {json.dumps(snapshot)}\n"
        f"[abflachung]\n{role or mock_role([])}"
        f"{params}"
        '[review]\nexecutor = "mock"\n'
        f"answers = {json.dumps(list(reviews))}\n"
        "[finalization]\n"
        f"target_workdir = {json.dumps(str(work))}\n"
        'target_ref = "HEAD"\ncommit_message = "Ergebnis"\n',
        encoding="utf-8",
    )
    with pytest.raises(SystemExit) as raised:
        main(
            [
                "-f",
                "abflachung",
                "start",
                "x-1",
                "--profile",
                str(profile),
                "--run-id",
                "abflachung",
                "--runs-dir",
                str(tmp_path / "runs"),
            ]
        )
    out, err = capsys.readouterr()
    return raised.value.code, json.loads(out), err


def mock_role(answers):
    return (
        'executor = "mock"\n'
        f"answers = {json.dumps([submitted(a) for a in answers])}\n"
    )


def http_role(server):
    """Executor ohne Werkzeuge vor dem Modellserver der Tests."""
    return (
        'executor = "openai-http"\nmodel = "lokal"\nmax_tokens = 512\n'
        f"base_url = {json.dumps(server.base_url)}\n"
    )


def submitted(answer):
    return json.dumps({"event": "submitted", "answer": answer})


def op_results(tmp_path):
    artifacts = tmp_path / "runs" / "abflachung" / "artifacts"
    return [
        json.loads(path.read_text("utf-8"))["result"]
        for path in sorted(artifacts.glob("op-*.json"))
    ]
