"""Übergaben und Halte der Phase series im Lauf mit echtem ki-dev
(ki-dev-ablauf-urq.15.2)."""

from __future__ import annotations

import json

from tests.abflachung_fixtures import NAME, delta, new, write_snapshot
from tests.abflachung_run_fixtures import (
    http_role,
    mock_role,
    op_results,
    start,
    submitted,
)
from tests.abflachung_run_fixtures import (
    real as real,  # noqa: F401
)
from tests.executors.test_openai_http import completion
from tests.executors.test_openai_http import (
    server as server,  # noqa: F401
)
from tests.test_abflachung_series import (
    AGENT,
    FIRST,
    GARDEN,
    THIRD,
    first_answer,
    third_answer,
)

MESSAGES = [("user", FIRST), ("assistant", AGENT), ("user", THIRD)]


def _results(work):
    return sorted((work / "results").rglob("*.md.json"))


def test_role_sees_no_marker_of_another_message(
    real, tmp_path, capsys, server
):
    write_snapshot(real, MESSAGES)
    server.replies.extend(
        (200, completion(submitted(answer)))
        for answer in (first_answer(), third_answer())
    )

    code, status, err = start(
        capsys, tmp_path, real, NAME, http_role(server)
    )

    assert (code, status["state"]) == (0, "finished"), err
    first, third = (
        "\n".join(m["content"] for m in request["messages"])
        for request in server.requests
    )
    assert "Apfelbaum" in first and "Birnbaum" not in first
    assert "Birnbaum" in third and "Apfelbaum" not in third
    assert f"Text: {GARDEN}" in third
    assert (real / "daten" / "stand.json").is_file()


def test_profile_limit_stops_run_at_long_excerpt(
    real, tmp_path, capsys
):
    write_snapshot(real, MESSAGES)
    long_text = " ".join([GARDEN] * 60)

    _, status, _ = start(
        capsys,
        tmp_path,
        real,
        NAME,
        mock_role([first_answer(long_text)]),
        params="[params.take]\ninline_chars = 1000\n",
    )

    assert status["status"] == "stopped"
    reason = status["reason"]
    assert "daten/pakete/000003.md: Stand-Ausschnitt mit " in reason
    assert "über der Grenze 1000 " in reason
    assert GARDEN not in reason
    assert [path.name for path in _results(real)] == ["000001.md.json"]


def test_exhausted_attempts_halt_at_decision_without_publishing(
    real, tmp_path, capsys
):
    write_snapshot(real, MESSAGES)
    wrong = delta(1, new("x", GARDEN, [9]))

    _, status, _ = start(
        capsys, tmp_path, real, NAME, mock_role([wrong, wrong])
    )

    assert status["status"] == "paused_interactive"
    assert status["state"] == "series.decision"
    assert _results(real) == []
    rejected = [
        result for result in op_results(tmp_path)
        if result.get("event") == "rejected"
    ]
    assert len(rejected) == 2
    assert json.dumps(rejected, ensure_ascii=False).count(
        "unbekannte Einheit"
    ) == 2
