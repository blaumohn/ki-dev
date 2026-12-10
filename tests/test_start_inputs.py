"""Quellen, ``stdin_file`` und Programme beim Start, über die CLI."""

import json
import shutil
import sys

import pytest

from ki_dev.adapter.executors import container as container_module
from ki_dev.ops.git.finalizer import StaticFinalizer
from ki_dev.runner import cli
from tests import test_runner_cli_package as base
from tests.fake_bd_command import BdScript
from tests.handoff_fixtures import _preflight_project
from tests.start_input_helpers import (
    HEADLINE,
    add_container,
    add_recheck,
    assert_finished,
    assert_halted,
    investigate_profile,
    invoke_flow,
    record_calls,
    set_refs,
    start_flow,
    use_test_program,
    with_recheck,
)
from tests.test_bead_input_refs import NOT_FOUND
from tests.test_container_process import _result
from tests.test_investigate_flow import write_guidelines
from tests.test_parent_sections import missing
from tests.test_recheck_start import _flow as recheck_flow
from tests.test_setup_check import (  # noqa: F401
    _bd,
    _store,
    isolated_bd,
)

pytestmark = pytest.mark.real_setup

project = base.project
needs_bd = pytest.mark.skipif(
    shutil.which("bd") is None, reason="bd fehlt"
)
MISSING = "ki-dev-fehlendes-programm"
_read_issue = cli.read_issue


@pytest.fixture
def without_setup(monkeypatch):
    """Nur die Eingabeprüfung; ohne Beads-Speicher."""
    for name in ("check_setup", "check_lengths"):
        monkeypatch.setattr(cli, name, lambda *_: None)


@pytest.fixture
def work(tmp_path, monkeypatch):
    """Arbeitsordner für den Ablauf investigate."""
    path = tmp_path / "work"
    path.mkdir()
    _preflight_project(path, checks="[]")
    write_guidelines(path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "_finalizer", lambda _: StaticFinalizer())
    return path


@pytest.mark.usefixtures("without_setup")
@pytest.mark.parametrize(
    "ref", ["bd:9", "docs/fehlt.md", "docs/fehlt/"]
)
def test_missing_source_halts(tmp_path, work, monkeypatch, ref):
    fake = tmp_path / "fake"
    fake.mkdir()
    BdScript(fake, stdout=NOT_FOUND, returncode=1).install(monkeypatch)
    set_refs(monkeypatch, ref)
    path = investigate_profile(tmp_path, work)
    err = assert_halted(tmp_path, monkeypatch, "investigate", path)
    assert HEADLINE in err
    assert f"metadata.handoff.source_refs[0]: {ref!r}" in err


@pytest.mark.usefixtures("without_setup")
def test_existing_sources_start_as_before(tmp_path, work, monkeypatch):
    fake = tmp_path / "fake"
    fake.mkdir()
    BdScript(fake, stdout='[{"id": "x-2"}]').install(monkeypatch)
    (work / "docs" / "ordner").mkdir(parents=True)
    (work / "docs" / "a.md").touch()
    set_refs(
        monkeypatch, "bd:2", "bd:x-2#anker", "docs/a.md",
        "docs/a.md#teil", "docs/ordner", "docs/ordner#teil",
    )
    calls = record_calls(monkeypatch)
    path = investigate_profile(tmp_path, work)
    assert_finished(start_flow(tmp_path, "investigate", path))
    assert len(calls) == 2


@pytest.mark.usefixtures("without_setup")
@pytest.mark.parametrize(("stdout", "code", "message"), [
    ("SECRET", 3, "bd endete mit Exit-Code 3"),
    ("SECRET", 0, "bd lieferte kein gültiges JSON"),
])
def test_other_bd_failure_has_fixed_message(
    tmp_path, work, monkeypatch, stdout, code, message,
):
    fake = tmp_path / "fake"
    fake.mkdir()
    BdScript(
        fake, stdout=stdout, stderr="SECRET", returncode=code
    ).install(monkeypatch)
    set_refs(monkeypatch, "bd:2")
    path = investigate_profile(tmp_path, work)
    err = assert_halted(tmp_path, monkeypatch, "investigate", path)
    assert message in err
    assert "SECRET" not in err


@pytest.mark.usefixtures("without_setup")
@pytest.mark.parametrize("container", [False, True])
@pytest.mark.parametrize(("stdin_file", "problem"), [
    ("../fehlt.sh", "stdin_file nicht lesbar"),
    ("innen.sh", "stdin_file muss außerhalb des Arbeitsordners"),
    ("/tmp/absolut.sh", "stdin_file muss relativ sein"),
])
def test_unusable_stdin_file_halts(
    tmp_path, project, monkeypatch, image_present, container,
    stdin_file, problem,
):
    (project / "innen.sh").touch()
    path = add_recheck(
        base.profile(tmp_path, project), [sys.executable], stdin_file
    )
    if container:
        add_container(tmp_path, path)
    err = assert_halted(tmp_path, monkeypatch, recheck_flow(), path)
    assert f"- recheck.stdin_file: {problem}" in err


@pytest.mark.usefixtures("without_setup")
def test_missing_profile_programs_halt_together(
    tmp_path, project, monkeypatch,
):
    path = use_test_program(base.profile(tmp_path, project), MISSING)
    add_recheck(path, [f"{MISSING}-recheck"])
    err = assert_halted(tmp_path, monkeypatch, recheck_flow(), path)
    assert f"'profile-unit': argv[0]: Programm '{MISSING}'" in err
    assert f"recheck.argv[0]: Programm '{MISSING}-recheck'" in err


@pytest.mark.usefixtures("without_setup")
def test_missing_project_programs_halt(tmp_path, project, monkeypatch):
    commands = {
        kind: f'[{{name="{kind}", argv=["{MISSING}-{kind}"], '
        "timeout_s=5}]"
        for kind in ("fix", "unit")
    }
    (project / "pyproject.toml").write_text(
        "[tool.ki-dev.handoff.preflight]\n"
        f"corrections = {commands['fix']}\n"
        f"checks = {commands['unit']}\n"
    )
    path = base.profile(tmp_path, project)
    path.write_text(path.read_text().split("[[tests]]")[0])
    err = assert_halted(tmp_path, monkeypatch, "implement", path)
    assert "Korrektur (`[tool.ki-dev.handoff.preflight.checks]`" in err
    for kind in ("fix", "unit"):
        assert f"'{kind}': argv[0]: Programm '{MISSING}-{kind}'" in err


@pytest.mark.usefixtures("without_setup", "image_present")
def test_container_checks_no_program(tmp_path, project, monkeypatch):
    monkeypatch.setattr(
        container_module, "run_cli_turn", lambda *_, **__: _result()
    )
    (project / ".beads").mkdir()  # der Container bindet ihn ein
    path = use_test_program(base.profile(tmp_path, project), MISSING)
    add_recheck(path, [MISSING])
    add_container(tmp_path, path)
    calls = base.writing_mock(monkeypatch)
    assert_finished(start_flow(tmp_path, recheck_flow(), path))
    assert calls


@pytest.mark.usefixtures("without_setup")
def test_program_with_slash_is_not_checked(
    tmp_path, project, monkeypatch,
):
    path = use_test_program(
        base.profile(tmp_path, project), f"./{MISSING}"
    )
    path.write_text(path.read_text() + "base_check = false\n")
    add_recheck(path, [f"scripts/{MISSING}"])
    calls = base.writing_mock(monkeypatch)
    result = start_flow(tmp_path, recheck_flow(), path)
    assert calls, (result.output, result.exception)
    assert HEADLINE not in result.output


@pytest.mark.usefixtures("without_setup")
def test_present_files_and_programs_start_as_before(
    tmp_path, project, monkeypatch,
):
    (tmp_path / "skript.py").write_text("")
    path = add_recheck(
        base.profile(tmp_path, project), [sys.executable, "-"],
        "../skript.py",
    )
    calls = base.writing_mock(monkeypatch)
    assert_finished(start_flow(tmp_path, recheck_flow(), path))
    assert calls


@pytest.mark.usefixtures("without_setup")
def test_all_missing_inputs_are_named_at_once(
    tmp_path, work, monkeypatch,
):
    set_refs(monkeypatch, "docs/eins", "Notiz dazu", "docs/zwei")
    path = add_recheck(
        investigate_profile(tmp_path, work), [MISSING], "../fehlt.sh"
    )
    flow = with_recheck("investigate")
    err = assert_halted(tmp_path, monkeypatch, flow, path)
    for part in (
        "source_refs[0]", "source_refs[2]", "recheck.stdin_file",
        "recheck.argv[0]",
    ):
        assert part in err
    assert err.count(HEADLINE) == 1
    assert "source_refs[1]" not in err


@pytest.mark.usefixtures("without_setup")
def test_resume_does_not_repeat_the_checks(tmp_path, work, monkeypatch):
    (work / "docs").mkdir()
    (work / "docs" / "a.md").touch()
    script = tmp_path / "skript.py"
    script.write_text("")
    set_refs(monkeypatch, "docs/a.md")
    path = add_recheck(
        investigate_profile(tmp_path, work, bound=1),
        [sys.executable, "-"], "../skript.py",
    )
    flow = with_recheck("investigate")
    calls = record_calls(monkeypatch)
    result = start_flow(tmp_path, flow, path)
    status = json.loads(result.stdout)["status"]
    assert status == "stopped", result.output
    (work / "docs" / "a.md").unlink()
    script.unlink()
    path.write_text(path.read_text().replace(
        "max_agent_calls = 1", "max_agent_calls = 6"
    ))
    result = invoke_flow(
        tmp_path, flow, "resume", "r", "--profile", str(path)
    )
    assert len(calls) == 2, (result.output, result.exception)
    assert HEADLINE not in result.output


def _real_start(tmp_path, work, monkeypatch, ref_of):
    """Vorgang mit echtem bd; ``ref_of`` bildet aus seiner ID die
    Quelle."""
    monkeypatch.setattr(cli, "read_issue", _read_issue)
    bead = _store(work)
    ref = ref_of(bead)
    _bd(work, "update", bead, "--metadata",
        json.dumps({"handoff": {"source_refs": [ref]}}))
    return bead, ref, investigate_profile(tmp_path, work)


@needs_bd
@pytest.mark.parametrize("ref_of", [
    lambda _: "bd:t-gibtesnicht",
    lambda bead: f"bd:{bead[:-1]}",
], ids=["unbekannt", "anfang-einer-id"])
def test_real_bd_missing_source_halts(
    tmp_path, work, monkeypatch, ref_of,
):
    bead, ref, path = _real_start(tmp_path, work, monkeypatch, ref_of)
    calls = record_calls(monkeypatch)
    result = invoke_flow(
        tmp_path, "investigate", "start", bead, "--profile", str(path),
        "--run-id", "r",
    )
    assert result.exit_code == 2, (result.output, result.exception)
    assert f"metadata.handoff.source_refs[0]: {ref!r}" in result.stderr
    assert calls == []
    assert not (tmp_path / "runs").exists()


@needs_bd
def test_real_bd_existing_source_starts(tmp_path, work, monkeypatch):
    bead, _, path = _real_start(
        tmp_path, work, monkeypatch, lambda bead: f"bd:{bead}#anker"
    )
    calls = record_calls(monkeypatch)
    result = invoke_flow(
        tmp_path, "investigate", "start", bead, "--profile", str(path),
        "--run-id", "r",
    )
    assert calls, (result.output, result.exception)
    assert HEADLINE not in result.output


def _chain(context):
    """Vorgang x-1 unter dem geschlossenen Eltern-Vorgang p;
    ``context`` ist dessen Abschnitt, ``None``: fehlt."""
    parent = {"id": "p", "title": "P", "description": "D",
              "issue_type": "epic", "status": "closed"}
    if context is not None:
        parent["metadata"] = {"handoff": {"parent_context": context}}
    bead = {
        "id": "x-1", "title": "Untersuchung", "description": "Frage",
        "design": "Lesen", "acceptance_criteria": "1. Ergebnis",
        "metadata": {"handoff": {"source_refs": ["docs/a.md"]}},
        "dependencies": [
            {"id": "p", "dependency_type": "parent-child"},
        ],
    }
    return {"x-1": bead, "p": parent}


def _chain_bd(tmp_path, work, monkeypatch, context):
    """Ersatz-bd als echter Prozess hinter dem echten Leser."""
    (work / "docs").mkdir()
    (work / "docs" / "a.md").touch()
    fake = BdScript(tmp_path, graph=_chain(context))
    fake.install(monkeypatch)
    monkeypatch.setattr(cli, "read_issue", _read_issue)
    return fake


def _files(root):
    return {
        path: path.read_bytes() for path in root.rglob("*")
        if path.is_file()
    }


@pytest.mark.usefixtures("without_setup")
def test_start_without_parent_section_halts(
    tmp_path, work, monkeypatch,
):
    _chain_bd(tmp_path, work, monkeypatch, None)
    path = investigate_profile(tmp_path, work)
    err = assert_halted(tmp_path, monkeypatch, "investigate", path)
    assert missing("p") in err


@pytest.mark.usefixtures("without_setup")
def test_resume_without_parent_section_stays_halted(
    tmp_path, work, monkeypatch,
):
    fake = _chain_bd(tmp_path, work, monkeypatch, "Ziel")
    path = investigate_profile(tmp_path, work, bound=1)
    calls = record_calls(monkeypatch)
    result = start_flow(tmp_path, "investigate", path)
    status = json.loads(result.stdout)["status"]
    assert status == "stopped", result.output
    fake.state["graph"] = _chain(None)
    before = _files(tmp_path / "runs")
    result = invoke_flow(tmp_path, "investigate", "resume", "r")
    assert result.exit_code == 2, (result.output, result.exception)
    assert missing("p") in result.stderr
    assert _files(tmp_path / "runs") == before
    assert len(calls) == 1
