"""Externe Parameterpakete über KI_DEV_FLOW_PATH und die CLI."""

import json
from pathlib import Path

import pytest
from plumbum import local

from ki_dev.cli import main
from ki_dev.flow.templates import text
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.git.finalizer import StaticFinalizer
from ki_dev.run_store import RunStore
from ki_dev.runner import cli
from ki_dev.step import projection

FLOW = '''\
name = "implement"
ops = "ki_dev.runner.cli"
templates = "external"
pattern_catalog = ["ki_dev:review"]
start = "implement"

[roles.worker]
beads = "none"
worktree = "write"

[roles.review]
beads = "none"
worktree = "read"

[[phase]]
id = "implement"
use = "write_review"
next = "finished"

[phase.template]
write = "write"
review = "review"
again = "review"

[phase.role]
write = "worker"
review = "review"
correction = "worker"
'''

TEMPLATES = {
    "write": "Paketvorlage außerhalb des Gerüsts: ${bead}\n\n"
             "${answer_done}\n",
    "review": "Paketprüfung: ${bead}\n\n${answer}\n",
    "decision-other": "Entscheidung: ${bead}\n",
    "write-again": "Schreiben fortsetzen: ${bead}\n\n"
                   "${answer_done}\n",
    "write-decision": "Schreibblockade: ${bead}\n",
    "decision-changes": "Korrektur: ${bead}\n\n${answer_done}\n",
}


@pytest.fixture
def external_package(tmp_path, monkeypatch):
    root = tmp_path / "pakete"
    templates = root / "templates" / "external"
    templates.mkdir(parents=True)
    (root / "implement.toml").write_text(FLOW, encoding="utf-8")
    for name, content in TEMPLATES.items():
        (templates / f"{name}.txt").write_text(
            content, encoding="utf-8"
        )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("KI_DEV_FLOW_PATH", str(root))
    issue = BeadInput(
        id="x-1", title="Auftrag", description="Beschreibung",
        design="Entwurf", acceptance_criteria="1. Ergebnis",
    )
    monkeypatch.setattr(projection, "read_issue", lambda *_: issue)
    monkeypatch.setattr(cli, "read_issue", lambda *_: issue)
    return root


def invoke(capsys, *args, code=0):
    with pytest.raises(SystemExit) as raised:
        main(list(args))
    out, err = capsys.readouterr()
    assert raised.value.code == code, (out, err)
    return out, err


def test_step_uses_external_template_and_answer_format(
    external_package, capsys,
):
    out, err = invoke(
        capsys, "-f", "implement", "step", "x-1", "implement"
    )
    assert str(external_package / "implement.toml") in err
    assert out.startswith("Paketvorlage außerhalb des Gerüsts: x-1")
    assert out.rstrip().endswith(text("turns", "answer-done"))


def test_mock_run_finishes_with_the_external_package(
    external_package, tmp_path, monkeypatch, capsys,
):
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
    monkeypatch.setattr(cli, "_finalizer", lambda _: StaticFinalizer())
    profile = tmp_path / "mock.toml"
    profile.write_text(
        f'workdir = {json.dumps(str(work))}\n'
        'access_profile = "write"\n'
        '[worker]\nexecutor = "mock"\nanswers = [\'{}\']\n'
        '[review]\nexecutor = "mock"\n'
        'answers = [\'{"event":"PASS","detail":"",'
        '"requirement_ref":null}\']\n'
        '[finalization]\n'
        f'target_workdir = {json.dumps(str(work))}\n'
        'target_ref = "HEAD"\ncommit_message = "Ergebnis"\n',
        encoding="utf-8",
    )
    runs = tmp_path / "runs"
    out, err = invoke(
        capsys, "-f", "implement", "start", "x-1",
        "--profile", str(profile), "--run-id", "external",
        "--runs-dir", str(runs),
    )
    assert str(external_package / "implement.toml") in err
    result = json.loads(out)
    assert result["status"] == "finished"
    assert result["state"] == "finished"
    turns = RunStore(runs, "external").run_dir / "handoffs" / "turns"
    assert any(
        path.read_text(encoding="utf-8").startswith(
            "Paketvorlage außerhalb des Gerüsts: x-1"
        ) for path in turns.glob("*.md")
    )


@pytest.mark.parametrize("command", ["step", "start"])
def test_missing_external_flow_is_reported(
    external_package, capsys, command,
):
    path = external_package / "external_only.toml"
    path.write_text(
        FLOW.replace('name = "implement"', 'name = "external_only"'),
        encoding="utf-8",
    )
    out, err = invoke(
        capsys, "-f", "external_only", "step", "x-1", "implement"
    )
    assert str(path) in err
    assert out.startswith("Paketvorlage außerhalb des Gerüsts: x-1")
    # Der eigene Name existiert nur im Paket, nie im Gerüst.
    path.unlink()
    (external_package / "implement.toml").unlink()
    out, err = invoke(
        capsys, "-f", "external_only", command, "x-1", code=2,
    )
    assert not out
    assert "Ablauf external_only nicht gefunden" in err
    assert str(path) in err


def test_documented_package_matches_the_fixture():
    doc = (
        Path(__file__).parents[1] / "docs" / "ablaufpakete.de.md"
    ).read_text(encoding="utf-8")
    assert f"```toml\n{FLOW}```" in doc
    for name, content in TEMPLATES.items():
        assert f"`templates/external/{name}.txt`" in doc
        assert f"```text\n{content}```" in doc
