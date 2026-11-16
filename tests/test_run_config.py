"""Weitere Profilfehler und Git-Identität an der Paket-CLI-Grenze."""

import pytest
from plumbum import local

from ki_dev.runner import cli
from ki_dev.runner.profile import ProfileError
from tests.test_runner_profile import BASE, profile

SECRET = "geheim-4711"


def test_finalization_without_data_mode_uses_the_supported_one(
    tmp_path, monkeypatch,
):
    monkeypatch.setattr(cli, "git_identity", lambda _: ("Test", "t@x"))
    finalization = profile(tmp_path).finalization
    finalization["target_ref"] = "refs/heads/main"

    assert cli._finalizer(finalization).data_mode == "file_proposal"
    with pytest.raises(ValueError, match="file_proposal"):
        cli._finalizer({**finalization, "data_mode": "beads_direct"})


@pytest.mark.parametrize(
    "text,field",
    [
        (BASE + f'[{SECRET}]\nvalue = 1\n', f"{SECRET}.executor"),
        (BASE.replace('executor = "mock"',
                      f'executor = "mock"\ntimeout_s = "{SECRET}"'),
         "worker.timeout_s"),
        (BASE.replace('workdir = "/tmp/project"', 'workdir = " "'),
         "workdir"),
        (BASE.replace('executor = "mock"',
                      f'executor = "manual"\nmodel = "{SECRET}"'
                      ).replace(
                          'answers = [\'{"event":"done",'
                          '"attempt":"{attempt}"}\']\n', ""
                      ), "worker.model"),
        (BASE.replace('model = "model-name"\n', ""), "review.model"),
        (BASE.replace('effort = "high"\n', ""), "review.effort"),
        (BASE.replace('access_profile = "write"',
                      'access_profile = "admin"'), "access_profile"),
        (BASE + '[flow_limits]\nchanges_rounds = 1.5\n',
         "flow_limits.changes_rounds"),
        (BASE + '[[tests]]\nname = "t"\nargv = []\n', "tests.0.argv"),
    ],
)
def test_errors_name_field_path_without_value(tmp_path, text, field):
    with pytest.raises(ProfileError) as caught:
        profile(tmp_path, text)

    assert str(caught.value).startswith(f"{field}:")
    if SECRET not in field:
        assert SECRET not in str(caught.value)


@pytest.mark.parametrize(
    "name,email",
    [("=", "="), ("Ada", "ki-dev@example.invalid")],
)
def test_start_rejects_placeholder_identity(tmp_path, name, email):
    repo = tmp_path / "ziel"
    repo.mkdir()
    git = local["git"]["-C", str(repo)]
    for args in (
        ["init", "-q", "-b", "main"],
        ["config", "user.name", name],
        ["config", "user.email", email],
    ):
        git[args].run(retcode=0, timeout=10)
    finalization = {
        "target_workdir": str(repo),
        "target_ref": "refs/heads/main",
        "commit_message": "Abschluss",
    }

    with pytest.raises(ValueError, match="finalization:.*Abhilfe"):
        cli._finalizer(finalization)
