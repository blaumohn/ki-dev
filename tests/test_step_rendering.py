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
