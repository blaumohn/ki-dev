"""Haltgründe an Profilgrenzen nennen ihren Profilschlüssel, und der
Halt nennt den Befehl zum Fortsetzen mit geändertem Profil
(ki-dev-ablauf-52zc)."""

import pytest

from ki_dev.run_store import RunStore
from ki_dev.runner.history import status_document
from ki_dev.runner.limits import (
    RUN_DEFAULTS,
    context_reason,
    limit_reasons,
    reserve_reason,
)
from ki_dev.runner.session_handoff import build_handoff
from tests.test_runner_limits import MEASURED, _prepared

LIMITS = {
    "run": {**RUN_DEFAULTS, "max_agent_calls": 6,
            "max_claude_cost_usd": 6},
    "role": {"worker": {"max_context_tokens": 150_000,
                        "max_usage_delta_percentage_points": 20.0}},
}


@pytest.mark.parametrize(
    ("measured", "reason"),
    [
        ({"cost_usd": 6.25852},
         "Claude-Kostengrenze erreicht: 6.25852 USD "
         "(Profil: limits.run.max_claude_cost_usd = 6)"),
        ({"calls": 6},
         "Aufrufgrenze erreicht: 6 "
         "(Profil: limits.run.max_agent_calls = 6)"),
        ({"tokens": 1_000_000},
         "Token-Grenze erreicht: 1000000 "
         "(Profil: limits.run.max_fresh_tokens = 1000000)"),
        ({"context": 172_138},
         "Kontextgrenze erreicht für worker: gemessen 172138 >= Grenze "
         "150000 (Profil: limits.role.worker.max_context_tokens = "
         "150000)"),
        ({"quota_left": 5.0},
         "Kontingentreserve unterschritten für worker: 5 % < 10 % "
         "(Profil: limits.run.min_remaining_percent = 10)"),
        ({"quota_delta": 25.0},
         "Aufgaben-Delta-Budget erreicht für worker: beobachteter "
         "kontoweiter Verbrauch seit Rollenbaseline im aktuellen "
         "Fenster 25 Prozentpunkte >= Budget 20 (Profil: "
         "limits.role.worker.max_usage_delta_percentage_points = 20)"),
        ({"quota_unmeasured": True},
         "Kontingent ungemessen für worker: kein frischer Messwert "
         "(Profil: limits.run.unmeasured_quota = halt)"),
    ],
)
def test_reason_keeps_its_start_and_names_the_profile_key(
    measured, reason,
):
    limits = {
        **LIMITS, "run": {**LIMITS["run"], "unmeasured_quota": "halt"},
    }
    assert limit_reasons({"role": "worker", **measured}, limits) == [
        reason
    ]


def test_context_and_reserve_reasons_name_their_keys():
    measured = {"role": "worker", "context": 150_000, "quota_left": 9.5}
    assert context_reason(measured, LIMITS).endswith(
        "(Profil: limits.role.worker.max_context_tokens = 150000)"
    )
    assert reserve_reason(measured, LIMITS).endswith(
        "(Profil: limits.run.min_remaining_percent = 10)"
    )


def test_role_without_own_limits_names_its_role_key():
    measured = {"role": "planner", "context": 80_000,
                "quota_delta": 20.0}
    assert limit_reasons(measured, LIMITS) == [
        "Kontextgrenze erreicht für planner: gemessen 80000 >= Grenze "
        "80000 (Profil: limits.role.planner.max_context_tokens = "
        "80000)",
        "Aufgaben-Delta-Budget erreicht für planner: beobachteter "
        "kontoweiter Verbrauch seit Rollenbaseline im aktuellen "
        "Fenster 20 Prozentpunkte >= Budget 20 (Profil: "
        "limits.role.planner.max_usage_delta_percentage_points = 20)",
    ]


def test_reasons_without_profile_value_stay_unchanged():
    measured = {
        "role": "worker", "cost_usd": float("nan"),
        "gaps": ["Verbrauch unbekannt: call-1"],
    }
    assert limit_reasons(measured, LIMITS) == [
        "Messwert cost_usd ist nicht endlich; kein Aufruf ohne "
        "Nachweis",
        "Verbrauch unbekannt: call-1",
    ]


def _note(tmp_path, status, reason, data):
    return build_handoff(
        RunStore(tmp_path, "r7"), flow="example", state="example.check",
        status=status, reason=reason, pending=None, data=data,
    )


CALLS = (
    "Aufrufgrenze erreicht: 6 (Profil: limits.run.max_agent_calls = 6)"
)


def test_stop_at_profile_limit_names_resume_with_profile(tmp_path):
    note = _note(tmp_path, "stopped", f"Verbrauch unbekannt; {CALLS}",
                 {"profile": {"path": "/p/eigen profil.toml"}})
    assert note["next"] == "ki-dev -f example resume r7"
    assert note["next_profile"] == (
        "ki-dev -f example resume r7 --profile '/p/eigen profil.toml'"
    )


def test_run_without_saved_profile_names_a_placeholder(tmp_path):
    note = _note(tmp_path, "stopped", CALLS, {})
    assert note["next_profile"] == (
        "ki-dev -f example resume r7 --profile PFAD"
    )


def test_profile_without_path_stays_visible(tmp_path):
    with pytest.raises(KeyError):
        _note(tmp_path, "stopped", CALLS, {"profile": {}})


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        ("stopped", "Verbrauch unbekannt: call-1"),
        ("stopped", None),
        ("context_paused", CALLS),
    ],
    ids=["ohne-profilwert", "ohne-grund", "nicht-gestoppt"],
)
def test_no_profile_command_without_stop_at_profile_limit(
    tmp_path, status, reason,
):
    note = _note(tmp_path, status, reason,
                 {"profile": {"path": "/p/profil.toml"}})
    assert "next_profile" not in note
    assert "--profile" not in str(note)


def _stopped_document(tmp_path, measurement):
    """Echte Kette note_stop → Halt-Notiz → Statusdokument."""
    run = _prepared(tmp_path)
    run.data["profile"] = {"path": "/p/profil.toml"}
    run._send("measured", measurement={**MEASURED, **measurement})
    assert run.status == "stopped"
    run._save()
    run._write_halt_note()
    return status_document(run.store)


def test_stop_at_unknown_usage_only_names_no_profile(tmp_path):
    unknown = "Verbrauch eines Agentenaufrufs unbekannt"
    document = _stopped_document(tmp_path, {
        "gaps": [unknown], "unknown_usage_calls": ["op-anderer"],
    })
    assert document["reason"] == unknown
    assert "next_profile" not in document
    assert "(Profil:" not in str(document)
    assert "--profile" not in str(document)


def test_stop_at_call_limit_names_resume_with_profile(tmp_path):
    document = _stopped_document(tmp_path, {"calls": 6})
    assert document["reason"] == (
        "Aufrufgrenze erreicht: 6 "
        "(Profil: limits.run.max_agent_calls = 6)"
    )
    assert document["next_profile"] == (
        f"ki-dev -f {document['next'].split()[2]} resume "
        f"{document['run_id']} --profile /p/profil.toml"
    )
