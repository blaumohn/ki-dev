"""Wächter und Zähler des gemeinsamen Review-Musters.

Grenzen stehen in limits.flow, die Zähler ausschließlich in data.
Der Runner speichert beides und stellt es bei resume wieder her.
"""

from __future__ import annotations

from ki_dev.ops.context.named_files import JUSTIFY, SPLIT
from ki_dev.runner.protocol import RunModel

FULL_CHECKS = "full_checks"
CHECKS_DEFERRED = "checks_deferred"
FACTS = "facts"


COUNT = {"type": "integer", "minimum": 1}
FLOW_LIMITS = {
    "changes_rounds": 5,
    "worker_attempts": 12,
    "max_failed_corrections": 2,
    "max_stagnant_changes": 3,
}
"""Standardwerte der Ablaufgrenzen (``limits.flow``): Runden der
Änderungen, Versuche des Schreibens, abgelehnte Korrekturen und
Änderungen ohne Fortschritt."""
FLOW_LIMITS_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": list(FLOW_LIMITS),
    "properties": dict.fromkeys([*FLOW_LIMITS, JUSTIFY, SPLIT], COUNT),
    "dependentRequired": {JUSTIFY: [SPLIT], SPLIT: [JUSTIFY]},
}
"""Ohne Standardwert: die Schwellen des Größenmaßes; nur beide oder
keine (:mod:`ki_dev.ops.context.named_files`)."""

class ReviewModel(RunModel):
    flow_limits = FLOW_LIMITS
    flow_limits_schema = FLOW_LIMITS_SCHEMA

    def __init__(self, pending=None, data=None, limits=None):
        super().__init__(pending, data, limits)
        self.data.setdefault("rounds", 0)
        self.data.setdefault("failed_corrections", self.data["rounds"])
        self.data.setdefault("attempts", 0)
        self.data.setdefault("fix_refs", [])
        self.data.setdefault("run_base", None)

    def full_checks(self) -> bool:
        """Der letzte Vorlauf lief vollständig (kein Teillauf)."""
        return FULL_CHECKS in (self.data.get(FACTS) or ())

    def rounds_left(self) -> bool:
        return (
            self.data["rounds"]
            < self.limits["flow"]["changes_rounds"]
        )

    def attempts_left(self) -> bool:
        return (
            self.data["attempts"]
            < self.limits["flow"]["worker_attempts"]
        )

    def write_authorized(self) -> bool:
        return self.data.get("write_authorized", False)

    def authorize_write(self) -> None:
        self.data["write_authorized"] = True

    def clear_write_authorization(self) -> None:
        self.data.pop("write_authorized", None)

    def count_round(self) -> None:
        self.data["rounds"] += 1

    def count_attempt(self) -> None:
        self.data["attempts"] += 1

    def count_failed_correction(self) -> None:
        self.data["failed_corrections"] += 1

    def reset_failed_corrections(self) -> None:
        self.data["failed_corrections"] = 0

    def reset_review_counters(self) -> None:
        """Zähler gelten je Phase (Kanten nach ``@next``)."""
        self.data.update(
            rounds=0, attempts=0, failed_corrections=0, fix_refs=[]
        )
        self.clear_write_authorization()

    def changes_refused(self) -> bool:
        return (
            self.data["failed_corrections"]
            >= self.limits["flow"]["max_failed_corrections"]
        )

    def _next_fix_refs(self) -> list[str]:
        verdict = self.data.get("verdict") or {}
        ref = verdict.get("requirement_ref")
        if verdict.get("event") != "fix" or not ref:
            return []
        refs = self.data["fix_refs"]
        return [*refs, ref] if refs and refs[-1] == ref else [ref]

    def stagnation(self) -> bool:
        # Wächter laufen vor Kantenaktionen: das aktuelle Urteil
        # mitzählen, ohne beim Prüfen die Laufdaten zu verändern.
        return (
            len(self._next_fix_refs())
            >= self.limits["flow"]["max_stagnant_changes"]
        )

    def note_verdict(self) -> None:
        self.data["fix_refs"] = self._next_fix_refs()
        self.data.pop("escalation_detail", None)

    def note_changes_refused(self) -> None:
        verdict = self.data.get("verdict") or {}
        self.data["escalation_detail"] = (
            "Korrekturen wiederholt abgelehnt; "
            "Ursache/Lösungsansatz vor weiterem Bau klären. "
            + verdict.get("detail", "")
        )

    def note_stagnation(self) -> None:
        refs = self.data["fix_refs"]
        self.data["escalation_detail"] = (
            f"Stillstand: {refs[-1]} bleibt seit {len(refs)} "
            "Korrekturrunden in Folge verletzt; "
            "Ursache/Lösungsansatz vor weiterem Bau klären."
        )


class FinalizationModel(ReviewModel):
    """Review-Muster mit Bestätigung des Beads-Stands am Freeze."""

    def checks_deferred(self) -> bool:
        """Der letzte Vorlauf war bis auf zurückgestellte Prüfungen der
        Stufe final grün; ein PASS führt in den Schlussvorlauf."""
        return CHECKS_DEFERRED in (self.data.get(FACTS) or ())

    def beads_accepted(self) -> bool:
        return self.data.get("changed_beads") is not None

    def run_bead_changed(self) -> bool:
        return self.data.get("bead_id") in (
            self.data.get("changed_beads") or ()
        )

    def clear_beads_changes(self) -> None:
        self.data.pop("changed_beads", None)

    def note_verdict(self) -> None:
        self.clear_beads_changes()
        super().note_verdict()

    def target_drifted(self) -> bool:
        verification = self.data.get("verification") or {}
        return verification.get("target_drifted") is True

    def note_reverify(self) -> None:
        self.data.pop("escalation_detail", None)

    def note_rebase_conflict(self) -> None:
        self.data["escalation_detail"] = (
            "Neu aufsetzen nicht möglich: "
            + str(self.data.get("rebase_detail") or "")
        )

    def note_recheck_failed(self) -> None:
        finding = self.data.get("finding") or "Teillauf ohne Befund"
        self.data["escalation_detail"] = (
            f"Vorlauf nach dem Neuaufsetzen nicht grün: {finding}"
        )


def check_guards(data: dict[str, object]) -> frozenset[str]:
    """Geltende Wächter des letzten Vorlaufs; sie wählen unter den
    Kanten von PASS und approve (Freeze oder Schlussvorlauf)."""
    model = FinalizationModel(None, data)
    holds = {
        FULL_CHECKS: model.full_checks(),
        CHECKS_DEFERRED: model.checks_deferred(),
    }
    return frozenset(name for name, held in holds.items() if held)
