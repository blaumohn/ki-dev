import pytest

from tests.bead_field_limits import assert_matching_lint_settings


@pytest.mark.parametrize(
    ("target_limits", "reported_value"),
    [({"design": 41}, "41"), ({}, "'<fehlt>'")],
    ids=["abweichend", "fehlend"],
)
def test_lint_config_mismatch_reports_field_and_values(
    target_limits, reported_value,
):
    source = {"max-chars": {"design": 40}, "max-chars-hint": {}}
    target = {"max-chars": target_limits, "max-chars-hint": {}}
    with pytest.raises(AssertionError) as error:
        assert_matching_lint_settings(source, target)
    assert str(error.value).splitlines()[0] == (
        f"lint.max-chars.design: Ziel-Repo {reported_value}, ki-dev 40"
    )
