"""Diagnose der Anteile einer zu langen Basisübergabe."""

from ki_dev.handoff_limit import REPO_ORIGIN, HandoffBaseTooLongError


def test_fixed_text_is_ranked_with_fields():
    fields = [("parent_context[0]", 405), ("acceptance_criteria", 124),
              ("title", 106), ("id", 18)]

    diagnosis = str(
        HandoffBaseTooLongError(5458, 5000, fields, REPO_ORIGIN)
    )

    assert (
        "Anteile (Zeichen): fester Text 4805, parent_context[0] 405"
        in diagnosis
    )


def test_fields_exceeding_total_do_not_produce_negative_fixed_text():
    diagnosis = str(
        HandoffBaseTooLongError(100, 50, [("title", 101)], REPO_ORIGIN)
    )

    assert "title 101" in diagnosis
    assert "fester Text" not in diagnosis
    assert "-1" not in diagnosis


def test_fields_equal_to_total_do_not_produce_fixed_text():
    diagnosis = str(
        HandoffBaseTooLongError(100, 50, [("title", 100)], REPO_ORIGIN)
    )

    assert "fester Text" not in diagnosis
