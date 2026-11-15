"""Verbrauchszwecke stammen aus Rollen und Musterzuständen."""

import pytest

from ki_dev.flow.model import FlowError, parse_flow, read_raw
from ki_dev.run_store import RunStore
from ki_dev.runner.dispatch import Dispatch
from ki_dev.runner.handoff import Handoff
from ki_dev.usage_accounting import UsagePurpose


def test_role_purpose_and_correction_are_booked(tmp_path):
    raw = read_raw("implement")
    raw["roles"]["auditor"] = raw["roles"].pop("review")
    raw["phase"][0]["role"]["review"] = "auditor"
    flow = parse_flow(raw)
    dispatch = Dispatch(flow, {}, lambda _: "", lambda *_: ({}, ""),
                        tmp_path, RunStore(tmp_path, "b"))
    for state, purpose in (
        ("implement.review", UsagePurpose.REVIEW),
        ("implement.correction", UsagePurpose.REPAIR),
        ("implement", UsagePurpose.IMPLEMENTATION),
    ):
        handoff = Handoff(state, "attempt", {})
        attribution = dispatch._attribution(handoff, object())
        assert attribution.purpose == purpose


def test_unknown_role_purpose_is_rejected():
    raw = read_raw("implement")
    raw["roles"]["review"]["purpose"] = "unknown"
    with pytest.raises(FlowError, match="roles.review.purpose"):
        parse_flow(raw)
