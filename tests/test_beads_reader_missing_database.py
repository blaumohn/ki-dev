import pytest

from ki_dev.ops.context.beads_reader import BeadsReadError, read_issue
from tests.fake_bd_command import BdScript

MISSING_DATABASE_LINE = "Error: no beads database found"


def test_missing_database_reports_workdir_and_remedy(
    monkeypatch, tmp_path
):
    fake = BdScript(
        tmp_path,
        returncode=1,
        stdout="",
        stderr=f"{MISSING_DATABASE_LINE}\nGEHEIMER-MARKER\n",
    )
    fake.install(monkeypatch)

    with pytest.raises(BeadsReadError) as info:
        read_issue("x-1", tmp_path)

    assert str(info.value) == (
        "bd findet für den Arbeitsordner keine Beads-Datenbank. "
        "BEADS_DIR auf das .beads-Verzeichnis des Projekts setzen."
    )


@pytest.mark.parametrize(
    ("code", "stdout", "stderr"),
    [
        (1, "", f"Unerwartete Ausgabe: {MISSING_DATABASE_LINE}\n"),
        (1, "GEHEIMER-MARKER", f"{MISSING_DATABASE_LINE}\n"),
        (2, "", f"{MISSING_DATABASE_LINE}\n"),
    ],
)
def test_similar_failures_keep_exit_code(
    monkeypatch, tmp_path, code, stdout, stderr
):
    fake = BdScript(
        tmp_path, returncode=code, stdout=stdout, stderr=stderr
    )
    fake.install(monkeypatch)

    with pytest.raises(BeadsReadError) as info:
        read_issue("x-1", tmp_path)

    assert str(info.value) == f"bd endete mit Exit-Code {code}"
