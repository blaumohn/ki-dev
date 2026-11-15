"""CLI-Ersatz mit Startbindung und einmaligem Resume-Ersatz."""

import json

import pytest

from ki_dev.run_store import RunStore
from ki_dev.runner import cli
from tests.test_runner_cli_package import invoke, profile, writing_mock
from tests.test_runner_cli_package import project as project


def stored(tmp_path):
    return RunStore(tmp_path / "runs", "adapter")


def start(tmp_path, path, *options):
    return invoke(
        tmp_path, "start", "x-1", "--profile", str(path),
        "--run-id", "adapter", *options,
    )


def test_inbox_binding_survives_resume(tmp_path, project):
    path = profile(tmp_path, project)
    result = start(tmp_path, path, "--adapter", "inbox")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["state"] == "implement"
    store = stored(tmp_path)
    assert store.load_record()["data"]["adapter_overrides"] == {
        "worker": "inbox", "review": "inbox",
    }
    prompt, = (store.run_dir / "inbox").glob("*.input.md")
    prompt.with_name(prompt.name.replace(
        ".input.md", ".answer.md"
    )).write_text('{}')
    result = invoke(tmp_path, "resume", "adapter")
    assert result.exit_code == 0, result.output
    document = json.loads(result.stdout)
    assert document["status"] == "awaiting_input"
    assert document["state"] == "implement.review"
    assert len(list((store.run_dir / "inbox").glob("*.input.md"))) == 2


def test_role_override_keeps_other_executor(tmp_path, project):
    path = profile(tmp_path, project)
    path.write_text(path.read_text().replace(
        '[review]\nexecutor = "mock"',
        '[review]\nexecutor = "inbox"',
    ))
    # Inbox-Profile dürfen keine Mock-Antwortfelder enthalten.
    lines = path.read_text().splitlines()
    in_review = False
    cleaned = []
    for line in lines:
        if line.startswith("["):
            in_review = line == "[review]"
        if not (in_review and line.startswith("answers =")):
            cleaned.append(line)
    path.write_text("\n".join(cleaned))
    result = start(tmp_path, path, "--adapter", "review=mock")
    assert result.exit_code == 0, result.output
    # Worker liefert {}, Review hat nach dem Ersatz keine Antwortliste.
    document = json.loads(result.stdout)
    assert document["state"] == "implement.review"
    assert "mock: keine Antwort" in document["reason"]
    data = stored(tmp_path).load_record()["data"]
    assert data["adapter_overrides"] == {
        "review": "mock",
    }


def test_resume_override_is_temporary(tmp_path, project, monkeypatch):
    path = profile(tmp_path, project)
    path.write_text(path.read_text().replace(
        "answers = ['{}', '{}']", "answers = []",
    ))
    assert start(tmp_path, path, "--adapter", "inbox").exit_code == 0
    factory = cli.executors
    seen = []

    def observe(*args, **kwargs):
        agents = factory(*args, **kwargs)
        seen.append(agents["worker"].spec.name)
        return agents

    monkeypatch.setattr(cli, "executors", observe)
    result = invoke(
        tmp_path, "resume", "adapter", "--adapter", "worker=mock",
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["state"] == "implement"
    assert "mock: keine Antwort" in json.loads(result.stdout)["reason"]
    result = invoke(
        tmp_path, "resume", "adapter", "--answer", "{}",
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "awaiting_input"
    assert seen == ["mock", "inbox"]


@pytest.mark.parametrize("value, allowed", [
    ("codex", "inbox, manual, mock"),
    ("claude", "inbox, manual, mock"),
    ("unknown", "inbox, manual, mock"),
    ("planner=manual", "review, worker"),
    ("review=unknown", "inbox, manual, mock"),
])
@pytest.mark.parametrize("command", ["start", "resume", "finished"])
def test_invalid_override_exits_before_executor(
    tmp_path, project, monkeypatch, value, allowed, command,
):
    path = profile(tmp_path, project)
    if command == "finished":
        writing_mock(monkeypatch)
        result = start(tmp_path, path)
        assert result.exit_code == 0, result.output
        assert json.loads(result.stdout)["status"] == "finished"
        path.unlink()
    elif command == "resume":
        result = start(tmp_path, path, "--adapter", "inbox")
        assert result.exit_code == 0, result.output

    def forbidden(*_args, **_kwargs):
        pytest.fail("Ungültiger Ersatz darf keinen Executor aufbauen")

    monkeypatch.setattr(cli, "executors", forbidden)
    if command == "finished":
        before = stored(tmp_path).record_path.read_bytes()
        monkeypatch.setattr(cli, "read_issue", forbidden)
    result = (
        start(tmp_path, path, "--adapter", value)
        if command == "start" else invoke(
            tmp_path, "resume", "adapter", "--adapter", value,
        )
    )
    assert result.exit_code == 2, result.output
    assert allowed in result.output
    if value in {"codex", "claude"}:
        assert "Profil" in result.output
    if command == "finished":
        assert stored(tmp_path).record_path.read_bytes() == before


def test_agent_profile_is_replaced_without_session_fields(
    tmp_path, project, monkeypatch,
):
    path = profile(tmp_path, project)
    path.write_text(path.read_text().replace(
        'executor = "mock"\nanswers = [\'{}\', \'{}\']',
        'executor = "codex"\nmodel = "unused"\neffort = "low"',
    ))
    factory = cli.executors
    seen = []

    def observe(profile, *args, **kwargs):
        seen.append(profile.roles)
        return factory(profile, *args, **kwargs)

    monkeypatch.setattr(cli, "executors", observe)
    result = start(
        tmp_path, path, "--adapter", "inbox",
        "--adapter", "review=mock",
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "awaiting_input"
    assert seen[0]["worker"]["executor"] == "inbox"
    assert "model" not in seen[0]["worker"]
    assert "effort" not in seen[0]["worker"]
    assert seen[0]["review"]["executor"] == "mock"
    store = stored(tmp_path)
    assert store.load_record()["data"]["profile"]["roles"][
        "worker"
    ]["executor"] == "codex"


def test_resume_keeps_repair_turn_until_next_handoff(tmp_path, project):
    from tests.test_repository_finalization import _git

    _git(project, "add", "-A")
    _git(project, "commit", "-qm", "Vollständige Laufbasis")
    path = profile(tmp_path, project)
    path.write_text("\n".join(
        line.replace('executor = "mock"', 'executor = "inbox"')
        for line in path.read_text().splitlines()
        if not line.startswith("answers =")
    ))
    result = start(tmp_path, path)
    assert result.exit_code == 0, result.output
    for _ in range(2):
        result = invoke(
            tmp_path, "resume", "adapter", "--answer", "{}",
        )
        assert result.exit_code == 0, result.output
        document = json.loads(result.stdout)
        assert document["status"] == "awaiting_input", document
        assert document["state"] == "implement.correction", document
        store = stored(tmp_path)
        operation = store.load_record()["pending"]["id"]
        directory = store.run_dir / "handoffs/turns"
        original, = directory.glob(f"{operation}-*.md")
        text = original.read_text()
        assert "Empfänger: Umsetzer (Vorlauf fehlgeschlagen)" in text
        assert "Kein Unterschied zum Stand vor der Schreibrunde" in text
        result = invoke(tmp_path, "resume", "adapter")
        assert result.exit_code == 0, result.output
        assert json.loads(result.stdout)["status"] == "awaiting_input"
        assert list(directory.glob(f"{operation}-*.md")) == [original]
        assert original.read_text() == text
    (project / "result.py").write_text('result = "erledigt"\n')
    result = invoke(tmp_path, "resume", "adapter", "--answer", "{}")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["state"] == "implement.review"
    store = stored(tmp_path)
    operation = store.load_record()["pending"]["id"]
    directory = store.run_dir / "handoffs/turns"
    original, = directory.glob(f"{operation}-*.md")
    text = original.read_text()
    result = invoke(tmp_path, "resume", "adapter")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "awaiting_input"
    assert list(directory.glob(f"{operation}-*.md")) == [original]
    assert original.read_text() == text


@pytest.mark.parametrize("value", [None, "inbox", "review=mock"])
def test_finished_resume_with_valid_option_keeps_run_unchanged(
    tmp_path, project, monkeypatch, value,
):
    writing_mock(monkeypatch)
    path = profile(tmp_path, project)
    result = start(tmp_path, path)
    assert result.exit_code == 0, result.output
    document = json.loads(result.stdout)
    assert document["status"] == "finished"
    path.unlink()
    store = stored(tmp_path)
    before = store.record_path.read_bytes()

    def forbidden(*_args, **_kwargs):
        pytest.fail("Abgeschlossener Lauf darf keine Wirkung starten")

    monkeypatch.setattr(cli, "read_issue", forbidden)
    monkeypatch.setattr(cli, "executors", forbidden)
    options = [] if value is None else ["--adapter", value]
    result = invoke(tmp_path, "resume", "adapter", *options)
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == document
    assert store.record_path.read_bytes() == before
