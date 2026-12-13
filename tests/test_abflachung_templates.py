"""Vorlagen und Ablaufdatei der Phase series im Paket abflachung."""

from __future__ import annotations

import json
import re

from ki_dev.flow.model import load_flow_file
from ki_dev.handoff.package_functions import Context
from tests.abflachung_fixtures import PACKAGE, ops, run_ops

TEMPLATES = PACKAGE / "templates" / "abflachung"
WORK = (TEMPLATES / "work.txt").read_text("utf-8")


def _block(name: str) -> str:
    match = re.search(
        rf"^{name} \(Anfang\)\n(.*?)^{name} \(Ende\)$",
        WORK,
        re.MULTILINE | re.DOTALL,
    )
    assert match, name
    return match.group(1)


def _wording(package: str, prefix: str) -> str:
    """Text einer Nachricht aus den Einheitszeilen des Beispiels."""
    return " ".join(
        line.split("] ", 1)[1]
        for line in package.splitlines()
        if re.match(rf"{prefix}[0-9]+ \[", line)
    )


def test_example_matches_units_and_passes_answer_and_check_delta(
    tmp_path,
):
    package = _block("BEISPIEL-PAKET")
    run_ops(
        tmp_path,
        [
            ("assistant", _wording(package, "K")),
            ("user", _wording(package, "E")),
        ],
    )
    assert ops().build_units(Context(tmp_path, {}, {})) == "unitized"
    assert (tmp_path / "daten/pakete/000002.md").read_text(
        "utf-8"
    ) == package
    module = ops()
    answer = json.loads(_block("BEISPIEL-ANTWORT"))
    assert answer["event"] == "submitted"
    validator = module.answer_contract.ANSWER
    assert list(validator.iter_errors(answer["answer"])) == []

    event = module.check_package(
        Context(
            tmp_path,
            {
                "package": "daten/pakete/000002.md",
                "answer": answer["answer"],
            },
        )
    )

    assert event == "passed"


def test_work_template_names_every_register_value():
    contract = ops().state_contract
    operations = contract.DELTA_SCHEMA["properties"]["operationen"]
    operation = operations["items"]
    names = {
        *operation["properties"]["op"]["enum"],
        *contract.KINDS,
        *contract.AUTHORS,
        *contract.RELATIONS,
    }
    missing = [name for name in sorted(names) if name not in WORK]
    assert missing == []


def test_review_template_maps_places_to_unit_and_wording():
    review = (TEMPLATES / "review.txt").read_text("utf-8")
    assert "daten/einheiten.jsonl (nachricht, von, bis → nr)" in review
    assert "daten/ausgang/" in review
    assert "Wortlaut der Paketdatei" in review


def test_series_lies_between_units_and_state():
    flow = load_flow_file(PACKAGE / "abflachung.toml")
    edges = {
        (t.source, t.event): t.target for t in flow.transitions
    }
    assert edges["units", "unitized"] == "series"
    assert edges["series.merge", "merged"] == "state"


def test_head_comment_requires_executor_without_tools():
    text = (PACKAGE / "abflachung.toml").read_text("utf-8")
    head = text.split('name = "abflachung"')[0]
    assert "Rolle abflachung braucht einen Executor ohne Werkzeuge" in (
        " ".join(line.lstrip("# ") for line in head.splitlines())
    )
