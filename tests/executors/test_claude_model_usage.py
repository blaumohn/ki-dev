from dataclasses import replace

import pytest

from ki_dev.adapter.executors.session_transcript import (
    ModelUse,
    TranscriptError,
    validate_transcript,
)
from tests.claude_session_fixtures import (
    chain,
    compacted_dialog,
    extract,
    human,
    problems_of,
    reply,
)

SECRET = "GEHEIMER-INHALT"


def answer(
    model="claude-test", effort="high", message_id=None, **extra
):
    entry = reply(SECRET, effort=effort, message_id=message_id)
    entry["message"]["model"] = model
    return entry | extra


def tool_use(message_id):
    """Assistant-Zeile ohne Dialogtext, nur mit tool_use-Block."""
    entry = reply(stop_reason="tool_use", message_id=message_id)
    entry["message"]["content"] = [
        {"type": "tool_use", "id": "t", "name": "Bash", "input": {}}
    ]
    return entry


def synthetic():
    """API-Fehlerzeile: Modell <synthetic>, ohne Stärke.

    Sie behält ihre message.id, damit nur der Filter für synthetische
    Zeilen sie ausschließt, nicht das Fehlen von Angaben.
    """
    entry = reply("API Error")
    del entry["effort"]
    entry["message"]["model"] = "<synthetic>"
    return entry | {"isApiErrorMessage": True}


def usage(*entries):
    return extract(chain([human(), *entries])).model_usage


def test_lines_with_one_message_id_are_one_response():
    assert usage(
        tool_use("m1"), answer(message_id="m1"), answer(message_id="m2")
    ) == (ModelUse("claude-test", "high", 2),)


def test_pairs_are_sorted_by_model_and_effort():
    assert usage(
        answer("claude-z", "high"),
        answer("claude-a", "medium"),
        answer("claude-a", "high"),
        answer("claude-a", "high"),
    ) == (
        ModelUse("claude-a", "high", 2),
        ModelUse("claude-a", "medium", 1),
        ModelUse("claude-z", "high", 1),
    )


def test_synthetic_lines_do_not_count():
    transcript = extract(chain([human(), synthetic(), answer()]))
    assert transcript.model_usage == (
        ModelUse("claude-test", "high", 1),
    )
    assert transcript.diagnostics["synthetic_or_error_excluded"] == 1
    assert "model_metadata_missing" not in transcript.diagnostics


@pytest.mark.parametrize("flag", ["isSidechain", "isMeta"])
def test_sidechain_and_meta_lines_do_not_count(flag):
    assert usage(answer("claude-sub", **{flag: True}), answer()) == (
        ModelUse("claude-test", "high", 1),
    )


def test_skipped_repeated_uuid_entry_does_not_count():
    # Ohne message.id zählte die Wiederholung sonst ein zweites Mal
    # als Zeile ohne Angabe.
    no_id = answer()
    del no_id["message"]["id"]
    rows = chain([human(), no_id, answer()])
    rows.append(rows[1] | {"parentUuid": None})
    transcript = extract(rows)
    assert transcript.diagnostics["repeated_uuid_records_skipped"] == 1
    assert transcript.diagnostics["model_metadata_missing"] == 1
    assert transcript.model_usage == (
        ModelUse("claude-test", "high", 1),
    )


def test_repeats_after_compaction_do_not_count():
    # Zeile 9 wiederholt Zeile 4; ohne message.id zählte sie sonst ein
    # zweites Mal als Zeile ohne Angabe.
    rows = compacted_dialog()
    del rows[3]["message"]["id"], rows[8]["message"]["id"]
    transcript = extract(rows)
    assert transcript.diagnostics["model_metadata_missing"] == 1
    assert transcript.model_usage == (
        ModelUse("claude-test", "high", 1),
    )


def test_message_model_is_reported_not_requested_model():
    assert usage(
        answer("claude-haiku", requestedModel="claude-opus")
    ) == (ModelUse("claude-haiku", "high", 1),)


def test_missing_effort_is_reported_as_none():
    entry = answer()
    del entry["effort"]
    assert usage(entry, answer("claude-a")) == (
        ModelUse("claude-a", "high", 1),
        ModelUse("claude-test", None, 1),
    )


def test_effort_missing_in_one_line_of_a_response_takes_the_other():
    entry = answer(message_id="m1")
    del entry["effort"]
    assert usage(entry, answer(message_id="m1")) == (
        ModelUse("claude-test", "high", 1),
    )


@pytest.mark.parametrize("field", ["model", "id"])
def test_missing_model_or_id_is_counted_not_fatal(field):
    entry = answer()
    del entry["message"][field]
    transcript = extract(chain([human(), entry, answer()]))
    assert transcript.diagnostics["model_metadata_missing"] == 1
    assert transcript.model_usage == (
        ModelUse("claude-test", "high", 1),
    )


def test_diagnostic_is_absent_without_missing_metadata():
    sub = answer(isSidechain=True)
    del sub["message"]["id"]
    transcript = extract(chain([human(), sub, answer()]))
    assert "model_metadata_missing" not in transcript.diagnostics


@pytest.mark.parametrize("entries", [[], [synthetic()]])
def test_session_without_model_response_gives_an_empty_tuple(entries):
    assert usage(*entries) == ()


@pytest.mark.parametrize(
    "where, path", [("top", "effort"), ("message", "message.id")]
)
def test_present_blank_metadata_is_a_line_error(where, path):
    entry = answer()
    if where == "top":
        entry["effort"] = " "
    else:
        entry["message"]["id"] = ""
    text = problems_of(chain([human(), entry]))
    assert text == f"Zeile 2: ungueltiges Feld {path} (pattern)"
    assert SECRET not in text


@pytest.mark.parametrize(
    "other",
    [
        answer("claude-other", message_id="m1"),
        answer(effort="low", message_id="m1"),
    ],
)
def test_same_message_id_with_another_pair_is_an_error(other):
    text = problems_of(chain([human(), answer(message_id="m1"), other]))
    assert text.startswith("Zeile 3: message.id mit abweichendem")
    assert SECRET not in text


def transcript_with(model_usage):
    return replace(
        extract(chain([human(), answer()])), model_usage=model_usage
    )


def contract_problems(model_usage) -> str:
    with pytest.raises(TranscriptError) as caught:
        validate_transcript(transcript_with(model_usage))
    return "\n".join(caught.value.problems)


@pytest.mark.parametrize(
    "model_usage, field",
    [
        ((ModelUse(" ", "high", 1),), "model_usage[0].model (pattern)"),
        ((ModelUse("m", "", 1),), "model_usage[0].effort (pattern)"),
        (
            (ModelUse("m", "high", 0),),
            "model_usage[0].responses (minimum)",
        ),
        ([{"model": "m"}], "model_usage[0] (type)"),
    ],
)
def test_contract_rejects_invalid_model_usage_by_field(
    model_usage, field
):
    assert contract_problems(model_usage) == f"Vertrag: Feld {field}"


def test_contract_rejects_a_duplicate_pair():
    use = ModelUse("m", "high", 1)
    assert "doppelt" in contract_problems((use, use))


@pytest.mark.parametrize(
    "pairs",
    [
        (ModelUse("m", "low", 1), ModelUse("m", "high", 1)),
        (ModelUse("m", "high", 1), ModelUse("m", None, 1)),
    ],
)
def test_contract_rejects_unsorted_pairs(pairs):
    assert "sortiert" in contract_problems(pairs)


@pytest.mark.parametrize(
    "model_usage",
    [
        None,
        (),
        (ModelUse("a", None, 2), ModelUse("a", "low", 1)),
        (ModelUse("a", "low", 1), ModelUse("b", "high", 3)),
    ],
)
def test_contract_accepts_none_empty_and_sorted_pairs(model_usage):
    validate_transcript(transcript_with(model_usage))
