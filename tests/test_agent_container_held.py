"""build behält Tags nicht beendeter Läufe (Laufschutz)."""

from __future__ import annotations

from tests.agent_container_fakes import fake_python
from tests.test_agent_container import sandbox as sandbox  # noqa: F401
from tests.test_runner_held_images import (
    legacy_record,
    run_record,
    save_run,
)

LISTED = "ki-dev-agent:test\nki-dev-agent:v-alt\nki-dev-agent:v-frei\n"


def build(sandbox, retcode=0):
    """Bau mit drei gelisteten Tags; stderr und die Image-Aufrufe."""
    fake_python(sandbox, sandbox.repo / ".venv/bin/python", "FROM=venv")
    (sandbox.log / "image-ls").write_text(LISTED)
    _, _, stderr = sandbox.run("build", retcode=retcode)
    return stderr, sandbox.logged("image-calls")


def removed(calls):
    return [call for call in calls if call.startswith("image rm")]


def runs(sandbox):
    return sandbox.state / "ki-dev/runs"


def test_tag_of_open_run_without_container_stays(sandbox):
    record = run_record("halted", "ki-dev-agent:v-alt")
    save_run(runs(sandbox), "anderes-repo", "lauf-1", record)
    record = run_record("running", "ki-dev-agent:v-alt")
    save_run(runs(sandbox), "repo", "lauf-2", record)
    stderr, calls = build(sandbox)
    assert removed(calls) == ["image rm ki-dev-agent:v-frei"]
    assert (
        "agent-container: Agent-Image ki-dev-agent:v-alt behalten"
        " (Lauf anderes-repo/lauf-1)" in stderr
    )
    assert (
        "agent-container: Agent-Image ki-dev-agent:v-alt behalten"
        " (Lauf repo/lauf-2)" in stderr
    )


def test_tag_of_finished_run_goes(sandbox):
    record = run_record("finished", "ki-dev-agent:v-alt")
    save_run(runs(sandbox), "repo", "lauf", record)
    stderr, calls = build(sandbox)
    assert removed(calls) == [
        "image rm ki-dev-agent:v-alt", "image rm ki-dev-agent:v-frei",
    ]
    assert "behalten" not in stderr


def test_legacy_record_lets_other_tags_go(sandbox):
    save_run(runs(sandbox), "repo", "alt", legacy_record())
    stderr, calls = build(sandbox)
    assert removed(calls) == [
        "image rm ki-dev-agent:v-alt", "image rm ki-dev-agent:v-frei",
    ]
    assert "Laufdaten nicht lesbar" not in stderr


def test_unreadable_record_keeps_every_tag(sandbox):
    record = run_record("halted", "ki-dev-agent:v-alt")
    record["data"]["task"]["agent_image"] = " "
    path = save_run(runs(sandbox), "repo", "lauf", record)
    stderr, calls = build(sandbox)
    assert removed(calls) == []
    assert (
        f"held_images: {path}: data.task.agent_image: pattern" in stderr
    )
    assert (
        "agent-container: alte Agent-Tags nicht entfernt"
        " (Laufdaten nicht lesbar)" in stderr
    )


def test_runs_root_that_is_no_folder_keeps_every_tag(sandbox):
    runs(sandbox).parent.mkdir(parents=True)
    runs(sandbox).write_text("")
    stderr, calls = build(sandbox)
    assert removed(calls) == []
    assert f"held_images: {runs(sandbox)}: " in stderr
