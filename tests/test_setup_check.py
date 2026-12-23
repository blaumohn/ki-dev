"""Einrichtungsprüfung beim Start, mit echtem bd und über die CLI."""

import json
import shutil
from dataclasses import replace

import pytest
from plumbum import local

from ki_dev.cli import main
from ki_dev.flow.model import load_flow
from ki_dev.flow_ops.review.answers import ReviewOps
from ki_dev.handoff import setup_check
from ki_dev.ops.context import bead_limits
from ki_dev.runner import cli
from ki_dev.tool_versions import load_tool_versions
from tests.fake_bd_command import BdScript
from tests.guideline_fixtures import write_guidelines
from tests.test_flow_map_start import _add_cut_review
from tests.test_runner_cli_package import profile, writing_mock
from tests.test_runner_cli_package import project as project_fixture

pytestmark = [
    pytest.mark.real_setup,
    pytest.mark.skipif(shutil.which("bd") is None, reason="bd fehlt"),
]

FIELDS = ("description", "design", "acceptance_criteria", "notes")
SWITCH = "validation.max-chars"
GUIDELINES = ".ki-dev/config.toml"


def _bd(cwd, *args):
    return local["bd"].run(args=list(args), cwd=cwd, timeout=30)[1]


def _git(cwd, *args):
    local["git"].run(args=["-C", cwd, *args], timeout=10)


@pytest.fixture(autouse=True)
def isolated_bd(tmp_path, git_identity, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    isolated = {
        "HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"),
        "BEADS_DIR": "", "BEADS_DB": "", "BD_DB": "",
    }
    for name, value in isolated.items():
        monkeypatch.setenv(name, value)
    # Plumbum führt seine eigene Umgebung neben ``os.environ``.
    with local.env(**isolated, GIT_CONFIG_GLOBAL=str(git_identity)):
        yield


@pytest.fixture
def project(tmp_path, monkeypatch):
    work = project_fixture.__wrapped__(tmp_path, monkeypatch)
    # Der Vorgang kommt echt aus bd.
    monkeypatch.setattr(cli, "read_issue", _read_issue)
    return work


_read_issue = cli.read_issue
_catalog = ReviewOps.catalog


def _store(work, *, limits=FIELDS, design="Design", switch=True):
    """Beads-Speicher mit Grenzen und einem Vorgang; liefert die ID.
    Den Schalter erst danach setzen: So entsteht auch ein alter, schon
    zu langer Vorgang."""
    if not (work / ".git").exists():
        _git(work, "init", "-q", "-b", "main")
    _bd(work, "init", "--quiet", "--prefix", "t", "--skip-agents",
        "--skip-hooks", "--stealth", "--non-interactive")
    for field in limits:
        _bd(work, "config", "set", f"lint.max-chars.{field}", "100")
    _bd(work, "config", "set", "lint.max-chars-hint.design",
        "Vorgang teilen")
    bead = _bd(
        work, "create", "Auftrag", "--description", "Beschreibung",
        "--design", design, "--acceptance", "1. [error] Ergebnis",
        "--metadata",
        '{"handoff":{"source_refs":["Notiz im Auftrag"]}}',
        "--silent",
    ).strip()
    if switch:
        _bd(work, "config", "set", SWITCH, "error")
    return bead


def _start(tmp_path, capsys, path, bead, flow="implement"):
    with pytest.raises(SystemExit) as caught:
        main([
            "-f", flow, "start", bead, "--profile", str(path),
            "--run-id", "r", "--runs-dir", str(tmp_path / "runs"),
        ])
    captured = capsys.readouterr()
    return caught.value.code, captured.out, captured.err


def _halted(tmp_path, capsys, monkeypatch, path, bead,
            flow="implement", code=2):
    """Der Start hält ohne Agentenaufruf und ohne Lauf."""
    calls = writing_mock(monkeypatch)
    actual, out, err = _start(tmp_path, capsys, path, bead, flow)
    assert actual == code, out + err
    assert calls == []
    assert not (tmp_path / "runs" / "r").exists()
    return err


def _rewrite_switch(monkeypatch, entry):
    """Schalter in ``bd config show`` ersetzen; ``None``: unbekannt."""
    original = bead_limits.run_bd

    def run_bd(args, workdir):
        code, text, err = original(args, workdir)
        if "show" not in args:
            return code, text, err
        entries = [e for e in json.loads(text) if e["key"] != SWITCH]
        return code, json.dumps(entries + [entry] * bool(entry)), err

    monkeypatch.setattr(bead_limits, "run_bd", run_bd)


@pytest.mark.parametrize("flow", ["implement", "materialize"])
def test_missing_limits_halt_before_first_call(
    tmp_path, project, monkeypatch, capsys, flow,
):
    bead = _store(project, limits=("description",))
    path = profile(tmp_path, project)
    if flow == "materialize":
        _add_cut_review(path)
    err = _halted(tmp_path, capsys, monkeypatch, path, bead, flow)
    config = project / ".beads" / "config.yaml"
    for field in FIELDS[1:]:
        assert f"{config}: lint.max-chars.{field} fehlt" in err
        assert f"bd config set lint.max-chars.{field} ZAHL" in err
    assert "lint.max-chars.description" not in err


def test_complete_setup_starts_as_before(
    tmp_path, project, monkeypatch, capsys,
):
    bead = _store(project)
    calls = writing_mock(monkeypatch)
    code, out, err = _start(
        tmp_path, capsys, profile(tmp_path, project), bead,
    )
    assert code == 0, out + err
    assert len(calls) == 2


@pytest.mark.parametrize("switch", [True, False], ids=["an", "aus"])
def test_worktree_without_beads_uses_main_folder_limits(
    tmp_path, project, monkeypatch, capsys, switch,
):
    """[real] Die Arbeitskopie hat kein eigenes ``.beads/``; Grenzen
    und Schalter kommen aus dem Hauptordner."""
    main_folder = tmp_path / "main"
    main_folder.mkdir()
    _git(main_folder, "init", "-q", "-b", "main")
    _git(main_folder, "commit", "-q", "--allow-empty", "-m", "start")
    bead = _store(main_folder, switch=switch)
    work = tmp_path / "copy"
    _git(main_folder, "worktree", "add", "-q", "-b", "work", str(work))
    shutil.copytree(
        project, work, dirs_exist_ok=True,
        ignore=shutil.ignore_patterns(".git"),
    )
    assert not (work / ".beads").exists()
    path = profile(tmp_path, work)
    if not switch:
        err = _halted(tmp_path, capsys, monkeypatch, path, bead)
        assert f"{main_folder / '.beads/config.yaml'}: {SWITCH}" in err
        return
    calls = writing_mock(monkeypatch)
    code, out, err = _start(tmp_path, capsys, path, bead)
    assert code == 0, out + err
    assert len(calls) == 2


def test_missing_store_names_remedy_without_beads_dir(
    tmp_path, project, monkeypatch, capsys,
):
    path = profile(tmp_path, project)
    err = _halted(tmp_path, capsys, monkeypatch, path, "t-1")
    assert (
        f"{project / '.beads'}: Beads-Speicher fehlt. Abhilfe: bd init "
        f"im Hauptordner {project}."
    ) in err
    assert "BEADS_DIR" not in err


def test_without_beads_role_switch_and_location_are_unchecked(
    tmp_path, monkeypatch,
):
    flow = load_flow("implement")
    roles = {n: {**r, "beads": "none"} for n, r in flow.roles.items()}
    flow = replace(flow, roles=roles)
    work = tmp_path / "w"
    work.mkdir()
    write_guidelines(work)
    monkeypatch.setattr(setup_check, "beads_dir", None)
    with pytest.raises(setup_check.SetupError, match="BEADS_DIR"):
        setup_check.check_setup(flow, work, True)
    _store(work, limits=(), switch=False)
    setup_check.check_setup(flow, work, True)


@pytest.mark.parametrize("answer", [
    "fehlt", "warn", "env", "env-ueberdeckt", "database", "unbekannt",
])
def test_switch_counts_only_as_error_in_config_file(
    tmp_path, project, monkeypatch, capsys, answer,
):
    bead = _store(project, switch=answer in ("warn", "env-ueberdeckt"))
    file = project / ".beads/config.yaml"
    want = (f"{file}: {SWITCH} steht hier nicht auf error; Umgebung"
            " und Datenbank zählen nicht. Abhilfe: bd config set ")
    if answer == "warn":
        _bd(project, "config", "set", SWITCH, "warn")
    if answer.startswith("env"):  # überdeckt auch richtige config.yaml
        local.env["BD_VALIDATION_MAX_CHARS"] = "warn"
        want = (f"{file}: bd liest {SWITCH} aus der Umgebungsvariable "
                "BD_VALIDATION_MAX_CHARS; nur config.yaml zählt. "
                "Abhilfe: BD_VALIDATION_MAX_CHARS entfernen;")
    if answer in ("database", "unbekannt"):
        entry = {"key": SWITCH, "value": "error", "source": "database"}
        _rewrite_switch(monkeypatch, answer == "database" and entry)
    if answer == "unbekannt":
        commit = load_tool_versions()["BD_COMMIT"]
        want = f"- bd kennt {SWITCH} nicht. Abhilfe: bd ab {commit}"
    path = profile(tmp_path, project)
    err = _halted(tmp_path, capsys, monkeypatch, path, bead)
    assert want in err
    assert "warn" not in err


@pytest.mark.parametrize("own", ["fehlt", "leer", "ohne-git"])
def test_foreign_store_names_both_paths_with_other_findings(
    tmp_path, project, monkeypatch, capsys, own,
):
    """bd liest über BEADS_DIR einen anderen Speicher als den, den die
    Agenten bekommen; die Sammelmeldung nennt auch fehlende Teile."""
    foreign = tmp_path / "fremd"
    foreign.mkdir()
    bead = _store(foreign, limits=FIELDS[:3], switch=False)
    store = foreign / ".beads"
    if own == "ohne-git":
        shutil.rmtree(project / ".git")
    if own == "leer":
        (project / ".beads").mkdir()
    monkeypatch.setenv("BEADS_DIR", str(store))
    local.env["BEADS_DIR"] = str(store)
    path = profile(tmp_path, project)
    err = _halted(tmp_path, capsys, monkeypatch, path, bead)
    agents = project / ".beads"
    assert {
        "fehlt": f"bekommen {agents} (fehlt), bd liest {store}.",
        "leer": f"bekommen {agents}, bd liest {store}.",
        "ohne-git": f"- {project}: Beads-Ort der Agenten nicht",
    }[own] in err, err
    assert "Abhilfe: Lauf aus dem" in err
    assert f"{store / 'config.yaml'}: lint.max-chars.notes fehlt" in err
    assert f"{SWITCH} steht hier nicht auf error" in err
    assert "BEADS_DIR" not in err and "fatal" not in err


def test_invalid_limit_names_key_not_value(
    tmp_path, project, monkeypatch, capsys,
):
    bead = _store(project)
    _bd(project, "config", "set", "lint.max-chars.design", "geheim")
    _bd(project, "config", "set", "lint.max-chars.notes", "0")
    err = _halted(
        tmp_path, capsys, monkeypatch, profile(tmp_path, project), bead,
    )
    for field in ("design", "notes"):
        finding = f"lint.max-chars.{field} keine positive ganze Zahl"
        assert finding in err
    assert "geheim" not in err


@pytest.mark.parametrize(("text", "problem"), [
    (None, "Datei fehlt"),
    ("[other]\nx = 1\n", "Tabelle [guidelines] fehlt"),
])
def test_missing_guideline_parameters_exit_1_with_all_findings(
    tmp_path, project, monkeypatch, capsys, text, problem,
):
    bead = _store(project, limits=())
    if text is None:
        (project / GUIDELINES).unlink()
    else:
        (project / GUIDELINES).write_text(text)
    err = _halted(
        tmp_path, capsys, monkeypatch, profile(tmp_path, project), bead,
        code=1,
    )
    assert f"{GUIDELINES}: {problem}" in err
    assert "[guidelines]\nsources = []" in err
    for field in FIELDS:
        assert f"lint.max-chars.{field} fehlt" in err


def test_missing_sources_and_preflight_are_reported_together(
    tmp_path, project, monkeypatch, capsys,
):
    bead = _store(project, limits=FIELDS[:3])
    write_guidelines(project)
    (project / GUIDELINES).write_text(
        '[guidelines]\nsources = [\n'
        '  { yaml = "a.yaml", document = "a.md" },\n'
        '  { yaml = "b.yaml", document = "b.md" },\n]\n'
    )
    (project / "pyproject.toml").write_text("[project]\nname = 'x'\n")
    path = profile(tmp_path, project)
    path.write_text(path.read_text().split("[[tests]]")[0])
    err = _halted(tmp_path, capsys, monkeypatch, path, bead)
    for name in ("a.yaml", "b.yaml"):
        assert f"- {name}: " in err
    assert "Datei anlegen" in err
    assert (
        "pyproject.toml: Tabelle tool.ki-dev.handoff.preflight fehlt"
        in err
    )
    assert "[[tests]] im Profil" in err
    assert "lint.max-chars.notes fehlt" in err


def test_too_long_design_halts_implement(
    tmp_path, project, monkeypatch, capsys,
):
    bead = _store(project, design="d" * 101)
    err = _halted(
        tmp_path, capsys, monkeypatch, profile(tmp_path, project), bead,
    )
    assert (
        f"{bead}: design hat 101 Zeichen, Grenze 100 "
        "(lint.max-chars.design). Vorgang teilen"
    ) in err


def test_materialize_starts_with_too_long_field(
    tmp_path, project, monkeypatch, capsys,
):
    bead = _store(project, design="d" * 101)
    # Der Katalogersatz der Fixture passt nur zum Bau-Ablauf.
    monkeypatch.setattr(ReviewOps, "catalog", _catalog)
    calls = writing_mock(monkeypatch)
    path = _add_cut_review(profile(tmp_path, project))
    code, out, err = _start(tmp_path, capsys, path, bead, "materialize")
    assert calls, out + err
    assert "zu lang" not in err


def test_unusable_bd_answer_has_fixed_message(
    tmp_path, project, monkeypatch, capsys,
):
    fake = tmp_path / "fake"
    fake.mkdir()
    script = BdScript(fake, stdout="SECRET", stderr="SECRET")
    script.install(monkeypatch)
    path = profile(tmp_path, project)
    err = _halted(tmp_path, capsys, monkeypatch, path, "t-1")
    assert "bd where lieferte keine brauchbare Antwort" in err
    assert "SECRET" not in err


def test_invalid_guideline_parameters_keep_loader_message(
    tmp_path, project, monkeypatch, capsys,
):
    bead = _store(project)
    (project / GUIDELINES).write_text("[kaputt")
    err = _halted(
        tmp_path, capsys, monkeypatch, profile(tmp_path, project), bead,
        code=1,
    )
    assert "kein gültiges TOML" in err
    assert "Einrichtung unvollständig" not in err


def test_invalid_preflight_table_keeps_loader_message(
    tmp_path, project, monkeypatch, capsys,
):
    bead = _store(project)
    (project / "pyproject.toml").write_text(
        "[tool.ki-dev.handoff.preflight]\nchecks = []\n"
    )
    path = profile(tmp_path, project)
    path.write_text(path.read_text().split("[[tests]]")[0])
    calls = writing_mock(monkeypatch)
    code, out, err = _start(tmp_path, capsys, path, bead)
    assert code == 2, out + err
    output = out + err
    assert "tool.ki-dev.handoff.preflight.checks: ist leer" in output
    assert "Einrichtung unvollständig" not in output
    assert calls == []
