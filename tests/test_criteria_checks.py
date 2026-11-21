"""Kriterien werden anhand wörtlicher Tokenfolgen abgeglichen."""

import pytest

from ki_dev.ops.checks.preflight_config import CommandSpec
from ki_dev.ops.context.bead_input import BeadInput
from ki_dev.ops.context.criteria_checks import criteria_without_checks


def issue(*criteria):
    text = "\n".join(f"{n}. {c}" for n, c in enumerate(criteria, 1))
    return BeadInput(acceptance_criteria=text)


def spec(*argv):
    return CommandSpec("x", argv, 60.0)


@pytest.mark.parametrize("argv", [
    ("sh", "-n", "x.sh"),
    ("env", "-i", "sh", "-n", "x.sh"),
])
def test_command_covered_by_contiguous_tokens(argv):
    assert criteria_without_checks(
        issue("`sh -n x.sh`"), [spec(*argv)]
    ) == ()


def test_program_path_does_not_match_name():
    assert criteria_without_checks(issue("`sh -n x.sh`"), [
        spec("/bin/sh", "-n", "x.sh"),
    ]) == ("Kriterium 1: `sh -n x.sh` ohne [[tests]]-Eintrag",)


def test_assignment_is_part_of_matched_tokens():
    criterion = issue("`MODE=1 env sh -n x.sh`")
    assert criteria_without_checks(criterion, [
        spec("MODE=1", "env", "sh", "-n", "x.sh"),
    ]) == ()
    assert criteria_without_checks(
        criterion, [spec("sh", "-n", "x.sh")]
    ) == (
        "Kriterium 1: `MODE=1 env sh -n x.sh` ohne [[tests]]-Eintrag",
    )


def test_single_non_test_path_is_not_command():
    assert criteria_without_checks(issue("`docs/a.md`"), []) == ()


def test_single_test_path_requires_entry():
    criterion = issue("`tests/test_x.py`")
    assert criteria_without_checks(criterion, [
        spec("python", "-m", "pytest", "tests/test_x.py"),
    ]) == ()
    assert criteria_without_checks(criterion, []) == (
        "Kriterium 1: `tests/test_x.py` ohne [[tests]]-Eintrag",
    )


def test_unbalanced_quote_is_not_command():
    assert criteria_without_checks(issue("`sh -n 'x.sh`"), []) == ()


def test_wording_preserves_quoted_spaces():
    assert criteria_without_checks(
        issue("`printf '%s' 'a  b'`"), []
    ) == (
        "Kriterium 1: `printf '%s' 'a  b'` ohne [[tests]]-Eintrag",
    )


def test_missing_commands_are_ordered_and_deduplicated_per_criterion():
    criterion = "`sh -n a.sh` und `sh -n b.sh` und `sh -n a.sh`"
    assert criteria_without_checks(
        issue(criterion, "`sh -n a.sh`"), []
    ) == (
        "Kriterium 1: `sh -n a.sh` ohne [[tests]]-Eintrag",
        "Kriterium 1: `sh -n b.sh` ohne [[tests]]-Eintrag",
        "Kriterium 2: `sh -n a.sh` ohne [[tests]]-Eintrag",
    )


def test_no_backticks_produces_no_finding():
    assert criteria_without_checks(issue("sh -n x.sh"), []) == ()


def test_noncontiguous_tokens_do_not_match():
    assert criteria_without_checks(issue("`sh -n x.sh`"), [
        spec("sh", "-n", "extra", "x.sh"),
    ]) == ("Kriterium 1: `sh -n x.sh` ohne [[tests]]-Eintrag",)
