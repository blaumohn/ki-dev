from __future__ import annotations

import pytest

from ki_dev.adapter.executors.contract import (
    ContextMeasurement,
    ContextStatus,
)
from ki_dev.flow_ops.implement.machine import Limits
from tests.test_context_guard import (
    ControlledExecutor,
    _agents,
    _review_json,
    _runtime,
    _task,
)


def test_resume_rechecks_context_instead_of_reusing_old_measurement(
    tmp_path,
):
    """Ein Sitzungswechsel/Resume darf die Grenzpruefung nicht
    stillschweigend umgehen: die naechste Runde wird erneut anhand des
    dann aktuellen Messwerts geprueft, nicht anhand des alten."""
    run_id = "run-ctx-resume-recheck"
    build_executor = ControlledExecutor("claude-cli", "Bau erledigt")
    build_executor.measurement = ContextMeasurement(
        ContextStatus.MEASURED, tokens=100
    )
    review_executor = ControlledExecutor(
        "claude-cli", _review_json(run_id, 1, "decision")
    )
    review_executor.measurement = ContextMeasurement(
        ContextStatus.MEASURED, tokens=100
    )
    build, review = _agents(build_executor, review_executor)

    with _runtime(tmp_path, run_id, build, review) as runtime:
        waiting = runtime.start(_task(run_id), Limits())
    assert waiting.status == "waiting_decision"
    assert build_executor.calls == 1
    assert review_executor.calls == 1

    # Zwischen den Runden waechst der reale Sitzungskontext der
    # Review-Rolle; die erneute Pruefung nach der Antwort muss das
    # abbilden, nicht den ersten (kleinen) Messwert weiterverwenden.
    review_executor.measurement = ContextMeasurement(
        ContextStatus.MEASURED, tokens=80_000
    )
    with _runtime(tmp_path, run_id, build, review) as resumed:
        result = resumed.resume("Klaerung erledigt.")

    assert result.status == "paused_interactive"
    assert "Kontextgrenze erreicht" in result.detail
    assert "review" in result.detail
    # Der urspruengliche Bau wird nicht wiederholt (kein neuer
    # Bauversuch), nur die Review-Rolle wird erneut geprueft.
    assert build_executor.calls == 1
    assert review_executor.calls == 1



@pytest.mark.parametrize(
    "measurement",
    [
        ContextMeasurement(ContextStatus.MEASURED, tokens=100),
        ContextMeasurement(ContextStatus.MEASURED, tokens=90_000),
        ContextMeasurement(ContextStatus.UNSUPPORTED),
        ContextMeasurement(
            ContextStatus.UNAVAILABLE, detail="Nachweis fehlt"
        ),
    ],
    ids=[
        "measured-small",
        "measured-over-limit",
        "unsupported",
        "unavailable",
    ],
)
def test_missing_role_budget_fails_loudly_regardless_of_context(
    tmp_path, measurement
):
    """xf2: ein fehlendes Rollenbudget ist keine gueltige
    Konfiguration und darf nicht stillschweigend uebergangen werden
    (Leitlinie 'Fallbacks verdecken keine Fehler') -- unabhaengig vom
    Kontextstatus, denn das Budget steuert auch Timeout und
    Verbrauchserfassung im Adapter. Rein per Mock reproduziert (kein
    echter Agenten-/CLI-Aufruf); die normale CLI-Konfiguration liefert
    immer ein TurnBudget, dieser Zustand entsteht nur durch einen
    ungueltig zusammengesetzten direkten Runtime-/Agent-Aufruf."""
    build_executor = ControlledExecutor("claude-cli", "Bau erledigt")
    build_executor.measurement = measurement
    review_executor = ControlledExecutor(
        "claude-cli", _review_json("run-ctx-no-budget", 1, "PASS")
    )
    build, review = _agents(build_executor, review_executor)
    build.budget = None

    with pytest.raises(ValueError, match="TurnBudget fehlt"), _runtime(
        tmp_path, "run-ctx-no-budget", build, review
    ) as runtime:
        runtime.start(_task("run-ctx-no-budget"), Limits())

    assert build_executor.calls == 0



