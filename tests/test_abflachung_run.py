"""Paket ``workflows/abflachung``: Fehlerpfade, Importe und Lauf mit
echtem ki-dev."""

from __future__ import annotations

import ast
import json
import sys

import pytest

from ki_dev.handoff.package_functions import Context
from tests.abflachung_fixtures import (
    AGENT,
    MARK,
    NAME,
    OWN,
    PACKAGE,
    PARAMS,
    PREFIX,
    delta,
    new,
    ops,
    read_jsonl,
    write_snapshot,
)
from tests.abflachung_run_fixtures import (
    mock_role,
    op_results,
    start,
)
from tests.abflachung_run_fixtures import (
    real as real,  # noqa: F401
)


def test_violated_snapshot_is_invalid_with_file_name_only(tmp_path):
    path = write_snapshot(
        tmp_path, [("user", OWN), ("assistant", AGENT)]
    )
    lines = path.read_text("utf-8").splitlines()
    second = json.loads(lines[2]) | {"position": 7}
    lines[2] = json.dumps(second, ensure_ascii=False)
    path.write_text("\n".join(lines) + "\n", "utf-8")

    event = ops().build_inventory(
        Context(tmp_path, {}, {"snapshot": NAME})
    )

    assert event["event"] == "invalid"
    assert event["meldung"].startswith(f"{NAME}: ")
    assert MARK not in event["meldung"]
    assert not (tmp_path / "daten").exists()


@pytest.mark.parametrize("snapshot", ["", "  \n"])
def test_empty_snapshot_path_is_invalid_with_field_path(
    tmp_path, snapshot
):
    event = ops().build_inventory(
        Context(tmp_path, {}, {"snapshot": snapshot})
    )

    assert event["event"] == "invalid"
    assert event["meldung"].startswith("params.inventory.snapshot")
    assert not (tmp_path / "daten").exists()


def test_inventory_rejects_file_name_without_session_prefix(tmp_path):
    write_snapshot(tmp_path, [("user", OWN)], name="sitzung.jsonl")

    event = ops().build_inventory(
        Context(tmp_path, {}, {"snapshot": "sitzung.jsonl"})
    )

    assert event == {
        "event": "invalid",
        "meldung": "sitzung.jsonl: UtteranceError",
    }


def test_segments_report_invalid_inventory_line_without_text(tmp_path):
    data = tmp_path / "daten"
    data.mkdir()
    record = {
        "kennung": "x",
        "rolle": "user",
        "position": 1,
        "zeit": None,
        "text": MARK,
    }
    (data / "nachrichten.jsonl").write_text(json.dumps(record) + "\n")

    event = ops().split_segments(Context(tmp_path, {}, PARAMS))

    assert event == {
        "event": "invalid",
        "meldung": (
            "nachrichten.jsonl: Zeile 1: kennung: verletzt pattern"
        ),
    }
    assert not (data / "abschnitte.jsonl").exists()


def test_package_imports_no_code_of_ki_dev_stimme():
    allowed = set(sys.stdlib_module_names) | {
        "jsonschema",
        "ki_dev",
        "plumbum",
    }
    for path in PACKAGE.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text("utf-8"))):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                names = [node.module]
            else:
                continue
            assert {name.split(".")[0] for name in names} <= allowed, (
                path
            )


def test_real_run_applies_two_deltas_and_reaches_finished(
    real, tmp_path, capsys
):
    answer = "Ja, so machen wir das."
    write_snapshot(
        real, [("user", OWN), ("assistant", AGENT), ("user", answer)]
    )
    first = new("w", "Garten", [1])
    second = new(
        "z",
        "Zustimmung",
        [1],
        art="entscheidung",
        kontext=[1, 2],
        bezug=[{"art": "ergaenzt", "ziel": "A-0001"}],
    )

    code, status, err = start(
        capsys,
        tmp_path,
        real,
        NAME,
        mock_role([delta(1, first), delta(3, second)]),
    )

    assert (code, status["state"]) == (0, "finished"), err
    stand = json.loads(
        (real / "daten" / "stand.json").read_text("utf-8")
    )
    assert [item["id"] for item in stand["aussagen"]] == [
        "A-0001",
        "A-0002",
    ]
    assert f"{PREFIX}#2:0-" in (real / "daten" / "stand.md").read_text(
        "utf-8"
    )
    assert {"event": "unitized"} in op_results(tmp_path)
    units = [
        (unit["nachricht"], unit["nr"], unit["klasse"])
        for unit in read_jsonl(real / "daten" / "einheiten.jsonl")
    ]
    assert units == [
        (f"{PREFIX}#1", 1, "eigen"),
        (f"{PREFIX}#2", 1, "agent"),
        (f"{PREFIX}#2", 2, "agent"),
        (f"{PREFIX}#3", 1, "eigen"),
    ]
    packages = real / "daten" / "pakete"
    assert sorted(path.name for path in packages.iterdir()) == [
        "000001.md",
        "000003.md",
    ]
    assert f"\nE1 [eigen] {answer}\n" in (
        packages / "000003.md"
    ).read_text("utf-8")
    starts = real / "daten" / "ausgang"
    assert sorted(path.name for path in starts.iterdir()) == [
        "000001.md",
        "000003.md",
    ]
    assert "A-0001" in (starts / "000003.md").read_text("utf-8")


def test_real_run_without_delta_file_is_rejected(
    real, tmp_path, capsys
):
    write_snapshot(real, [("assistant", AGENT)])

    _, status, err = start(capsys, tmp_path, real, NAME)

    assert status["state"] == "rejected", err
    assert {
        "event": "invalid",
        "meldung": "params.state.deltas: keine Deltadatei",
    } in op_results(tmp_path)
    assert not (real / "daten" / "stand.json").exists()


def test_real_run_with_violated_snapshot_is_rejected(
    real, tmp_path, capsys
):
    (real / NAME).write_text(f"{MARK}\n", "utf-8")

    _, status, _ = start(capsys, tmp_path, real, NAME)

    assert status["state"] == "rejected"
    artifacts = tmp_path / "runs" / "abflachung" / "artifacts"
    (artifact,) = artifacts.glob("op-*.json")
    assert json.loads(artifact.read_text("utf-8"))["result"] == {
        "event": "invalid",
        "meldung": f"{NAME}: SnapshotError",
    }
    assert not (real / "daten").exists()
