"""Zustände und Fehlerwege des Umsetzungsablaufs."""

from ki_dev.flow.model import load_flow


def test_implement_has_exactly_the_expected_states():
    flow = load_flow("implement")
    assert set(flow.states) == {
        "implement",
        "implement.review",
        "implement.correction",
        "implement.decision",
        "implement.blocked",
        "implement.preflight",
        "implement.final_checks",
        "implement.freeze",
        "implement.finalize_history",
        "implement.verify",
        "implement.integrate",
        "implement.verify_drift",
        "implement.rebase",
        "implement.rebase_checks",
        "source",
        "finished",
        "error",
    }


def test_preflight_failure_never_reaches_review():
    flow = load_flow("implement")
    failures = flow.candidates("implement.preflight", "checks_failed")
    assert {(edge.target, edge.cond) for edge in failures} == {
        ("implement.correction", ("attempts_left",)),
        ("implement.preflight", ("!attempts_left",)),
    }


def test_finalization_errors_reach_error_state():
    flow = load_flow("implement")
    for state in (
        "implement.freeze",
        "implement.finalize_history",
        "implement.verify",
        "implement.integrate",
    ):
        (edge,) = flow.candidates(state, "finalization_error")
        assert edge.target == "error"
