"""Explizite Belegordner: Profilgrenze und schreibgeschützter Aufruf."""

import json

import pytest

from ki_dev.adapter.executors import container as container_module
from ki_dev.runner import cli
from ki_dev.runner.container import container_process
from ki_dev.runner.profile import (
    ProfileError,
    _validate,
    load_profile,
    profile_schema,
)
from tests.container_probe import patch_container_run
from tests.test_container_process import _result
from tests.test_runner_cli_package import invoke, profile
from tests.test_runner_cli_package import project as project
from tests.test_runner_profile import BASE

pytestmark = pytest.mark.usefixtures("image_present")


def container_profile(tmp_path, references):
    launcher = tmp_path / "agent-container"
    launcher.touch()
    path = tmp_path / "references.toml"
    path.write_text(
        BASE + "\n[container]\n"
        f"launcher = {json.dumps(str(launcher))}\n"
        f"references = {json.dumps(references)}\n",
        encoding="utf-8",
    )
    return load_profile(path)


def test_references_reach_visibility_check_and_command(
    tmp_path, monkeypatch
):
    paths = [
        tmp_path / "Belege mit Leerzeichen",
        tmp_path / "protocols",
    ]
    for path in paths:
        path.mkdir()
    loaded = container_profile(tmp_path, list(map(str, paths)))
    seen = []

    def run(argv, **kwargs):
        seen.append(argv)
        return _result()

    patch_container_run(monkeypatch, run)
    process = container_process(loaded.container, "agent:test")
    process(["agent", "argument"], stdin="", cwd=tmp_path)
    assert len(seen) == 2
    for argv in seen:
        mounts = [
            argv[i + 1]
            for i, arg in enumerate(argv)
            if arg == "--mount-ro"
        ]
        assert mounts == list(map(str, paths))
        assert argv.index("--mount-ro") < argv.index("run")
        assert "--mount" not in argv
    assert seen[0][seen[0].index("run") + 1 :][:2] == ["test", "-f"]
    assert seen[1][-3:] == ["run", "agent", "argument"]


@pytest.mark.parametrize("references", [None, []])
def test_no_implicit_reference_mount(tmp_path, monkeypatch, references):
    launcher = tmp_path / "agent-container"
    launcher.touch()
    values = {"launcher": str(launcher)}
    if references is not None:
        values["references"] = references
    seen = []

    def run(argv, **kwargs):
        seen.append(argv)
        return _result()

    patch_container_run(monkeypatch, run)
    container_process(values, "agent:test")(
        ["true"], stdin="", cwd=tmp_path
    )
    assert all("--mount-ro" not in argv for argv in seen)


@pytest.mark.parametrize("kind", ["missing", "file"])
def test_invalid_reference_blocks_start_without_run(
    tmp_path,
    project,
    monkeypatch,
    kind,
):
    reference = tmp_path / "reference"
    if kind == "file":
        reference.touch()
    launcher = tmp_path / "agent-container"
    launcher.touch()
    path = profile(tmp_path, project)
    with path.open("a") as stream:
        stream.write(
            "\n[container]\n"
            f"launcher = {json.dumps(str(launcher))}\n"
            f"references = [{json.dumps(str(reference))}]\n"
        )

    def forbidden(*args, **kwargs):
        pytest.fail(
            "Ungültige Belege müssen vor dem Lauf abgewiesen werden"
        )

    monkeypatch.setattr(cli, "read_issue", forbidden)
    monkeypatch.setattr(cli, "_finalizer", forbidden)
    monkeypatch.setattr(cli, "executors", forbidden)
    monkeypatch.setattr(container_module, "run_cli_turn", forbidden)
    result = invoke(tmp_path, "start", "x-1", "--profile", str(path))
    assert result.exit_code == 2, result.output
    assert (
        "container.references.0: vorhandener Ordner erforderlich"
        in result.output
    )
    assert not (tmp_path / "runs").exists()


@pytest.mark.parametrize(
    "value", ['"/tmp"', "null", "[3]", '[""]', '[" "]']
)
def test_reference_schema_rejects_invalid_values(value):
    # null ist kein TOML-Wert; den entsprechenden In-Memory-Vertrag
    # prüfen wir über dasselbe Schema wie der Profillader.
    with pytest.raises(ProfileError, match=r"container.references"):
        _validate(
            {
                "workdir": "/tmp",
                "access_profile": "write",
                "finalization": {
                    "target_workdir": "/tmp",
                    "target_ref": "HEAD",
                    "commit_message": "Ergebnis",
                },
                "container": {"references": json.loads(value)},
            },
            profile_schema(),
        )


def test_relative_and_home_paths_stay_stable_after_chdir(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "evidence").mkdir()
    loaded = container_profile(tmp_path, ["evidence", "~/evidence"])
    monkeypatch.chdir(tmp_path / "evidence")
    process = container_process(loaded.container, "agent:test")
    assert process.references == (tmp_path / "evidence",) * 2
