"""Formale Ausgabe der Review-Rolle des Ablaufs implement: Laufhülle
(``run_id``, ``round_id``) prüfen, dann den gemeinsamen Urteilskern
aus :mod:`ki_dev.review_decision`, und das Urteil an den Auftrag
binden."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from ki_dev.adapter.contract import ReviewVocabulary, RunTask
from ki_dev.flow.model import Verdict
from ki_dev.flow_ops.implement.machine import IMPLEMENT
from ki_dev.ops.checks.options import (
    CONTROL_SCHEMA,
    check_control,
    control_from,
    ignore_pass_control,
    normalize_control,
)
from ki_dev.ops.checks.preflight import load_preflight_config
from ki_dev.review_decision import (
    ReviewContractError,
    bind_requirement,
    cli_schema,
    load_json_object,
    parse_verdict,
)
from ki_dev.runner.review_output import AgentProtocolError

# Review-Antworten des Umsetzungsablaufs, einmal aus dem Ablauf gebildet
# und dem Adapter mitgegeben (Adapter kennen keinen Ablauf).
REVIEW_VOCABULARY = ReviewVocabulary(
    events=IMPLEMENT.review_events(),
    changes=IMPLEMENT.events_with(Verdict.CHANGES)[0],
    unbound=IMPLEMENT.unbound_changes_event(),
    texts={
        name: item.text
        for name, item in IMPLEMENT.finding_classes.items()
    },
    questions=IMPLEMENT.review_questions,
)

@dataclass(frozen=True)
class ReviewDecision:
    run_id: str
    round_id: int
    event: str
    detail: str = ""
    requirement_ref: str | None = None
    answers: Mapping[str, str] = field(default_factory=dict)
    observations: tuple[str, ...] = ()
    preflight_args: Mapping[str, str] = field(default_factory=dict)
    preflight_skip: Mapping[str, str] = field(default_factory=dict)


def review_output_schema() -> dict:
    """Antwortform für die CLI: Laufhülle um den Kern; die Werte der
    Hülle und die Regeln zwischen den Feldern prüft
    :func:`parse_review_decision`."""
    schema = cli_schema(IMPLEMENT)
    schema["required"] = [*_IDENTITY, *schema["required"]]
    schema["properties"] = {
        "run_id": {"type": "string"},
        "round_id": {"type": "integer"},
        **schema["properties"],
    }
    return schema


def parse_review_decision(
    raw: str, *, run_id: str, round_id: int
) -> ReviewDecision:
    """Laufhülle (run_id, round_id) prüfen, dann den gemeinsamen Kern
    aus review_decision; Vertragsfehler werden AgentProtocolError."""
    try:
        value = normalize_control(load_json_object(raw))
        _check_identity(value, run_id, round_id)
        core = {k: v for k, v in value.items() if k not in _IDENTITY}
        verdict = parse_verdict(core, IMPLEMENT, CONTROL_SCHEMA)
        check_control(
            verdict, core, lambda: load_preflight_config(Path.cwd())
        )
        verdict, core = ignore_pass_control(verdict, core)
        args, skip = control_from(core)
    except ReviewContractError as exc:
        raise AgentProtocolError(str(exc)) from exc
    return ReviewDecision(
        run_id,
        round_id,
        verdict.event,
        verdict.detail,
        verdict.requirement_ref,
        verdict.answers,
        verdict.observations,
        args,
        skip,
    )


_IDENTITY = ("run_id", "round_id")


def _check_identity(value: dict, run_id: str, round_id: int) -> None:
    if any(key not in value for key in _IDENTITY):
        raise ReviewContractError(
            "Review-Ausgabe hat nicht exakt die erwarteten Felder"
        )
    received_round = value["round_id"]
    if (
        value["run_id"] != run_id
        or isinstance(received_round, bool)
        or not isinstance(received_round, int)
        or received_round != round_id
    ):
        raise ReviewContractError(
            "Review-Ausgabe gehoert zu fremdem Lauf oder fremder Runde"
        )


def bind_review_decision(
    decision: ReviewDecision, task: RunTask
) -> ReviewDecision:
    """CHANGES an ein Abnahmekriterium des Laufs binden (gemeinsame
    Regel ``bind_requirement``)."""
    return bind_requirement(
        decision, task.acceptance_criterion_refs(), IMPLEMENT
    )
