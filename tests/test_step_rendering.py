"""Eingaben der deklarierten Übergabe."""

import pytest

from ki_dev.step.rendering import InputMissingError, missing_input


def test_missing_input_reports_origin_and_accepts_present_value():
    inputs = [("facts", "review")]
    missing_input("Übergabe", inputs, {"facts": None})

    with pytest.raises(InputMissingError) as error:
        missing_input("Übergabe", inputs, {})

    assert str(error.value) == (
        "Übergabe braucht facts "
        "(aus review; Antwort mitgeben: review=DATEI.json)"
    )


def test_optional_input_may_be_absent_but_required_object_may_not():
    optional = [("feedback", {"from": "write", "optional": True})]
    required = [("feedback", {"from": "write", "optional": False})]
    missing_input("Übergabe", optional, {})
    with pytest.raises(InputMissingError, match="aus write"):
        missing_input("Übergabe", required, {})
