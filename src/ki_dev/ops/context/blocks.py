"""Gemeinsame Felder und Kontextbausteine der Übergaben (Gerüst).

Der Ablauf (z. B. ``map.toml``) deklariert je Übergabe eine Vorlage und
die Kontextbausteine in ihrer Reihenfolge. Was ein Platzhalter der
Vorlage (:data:`FIELDS`) und was ein Baustein (:data:`BLOCKS`) unter
seinem Namen liefert, steht hier; der Aufrufer steckt beides in den
Ausführer (``runner.turns``). Beide erhalten dieselbe Eingabe,
:class:`~ki_dev.ops.context.turn_input.TurnInput`.
"""

from __future__ import annotations

import shlex
from collections.abc import (
    Callable,
    Collection,
    Iterable,
    Sequence,
)
from typing import cast

from ki_dev.flow.answer_choice import answer_effect, choose_answer
from ki_dev.flow.model import Flow, FlowError, Transition, Turn
from ki_dev.flow.roles import addressed_to_human
from ki_dev.flow.templates import render, text
from ki_dev.ops.checks.options import ARGS_OPTION, SKIP_OPTION
from ki_dev.ops.checks.preflight import (
    artifact_line,
    format_command_result,
)
from ki_dev.ops.context.bead_input import criterion_line
from ki_dev.ops.context.checks import check_lines
from ki_dev.ops.context.contract import TEXTS, one_line
from ki_dev.ops.context.criteria_commands import criteria_command_lines
from ki_dev.ops.context.decision_block import halt_decision
from ki_dev.ops.context.feedback_fields import (
    quoted_lines,
    rejection_rule,
)
from ki_dev.ops.context.guidelines import guideline_lines
from ki_dev.ops.context.named_files import named_file_lines
from ki_dev.ops.context.parent_sections import (
    parent_context_rule,
    parent_section_sizes,
    parent_sections,
)
from ki_dev.ops.context.recipient_fields import (
    answer_done,
    no_subagents,
    relay_answer,
)
from ki_dev.ops.context.source_refs import ref_line
from ki_dev.ops.context.turn_input import MissingTurnData, TurnInput
from ki_dev.review_decision import ReviewVerdict

OUTSIDE_BASE = frozenset({"report", "finding", "attempt", "guidelines"})
"""Bausteine, die nicht zur Basis der Übergabe zählen (Basisgrenze).

``finding`` ist wie ``report`` ein Prüfbefund (Vorlaufbefund der
Korrektur); seine Länge wächst mit der Prüfliste."""

CHECK_BLOCKS = frozenset({"checks", "criteria_commands"})
"""Bausteine, die die aufgelöste Prüfliste brauchen."""


# --- Felder -----------------------------------------------------------


def _bead(turn: TurnInput) -> str:
    issue = turn.issue
    return f"{one_line(issue.id)} - {one_line(issue.title)}"


def _output(turn: TurnInput) -> str:
    name = "verdict" if turn.pass_allowed else "verdict-partial"
    return text(TEXTS, name)


def _verdict(turn: TurnInput) -> ReviewVerdict:
    if turn.verdict is None:
        raise MissingTurnData("verdict")
    return turn.verdict


def _judgement(turn: TurnInput) -> str:
    return turn.flow.verdict(_verdict(turn).event).value


def _answer(turn: TurnInput) -> str:
    """Antwortblock des Reviews mit der Grenze von ``detail``."""
    if turn.review_detail_limit is None:
        raise MissingTurnData("review_detail_limit")
    return render(
        TEXTS, "answer-json", detail_limit=turn.review_detail_limit
    )


def _detail(turn: TurnInput) -> str:
    return one_line(_verdict(turn).detail)


FIELDS: dict[str, Callable[[TurnInput], object]] = {
    "bead": _bead,
    "common": lambda _turn: text(TEXTS, "common"),
    "no_subagents": no_subagents,
    "rules": lambda _turn: text(TEXTS, "review-rules"),
    "output": _output,
    "answer": _answer,
    "answer_done": answer_done,
    "relay_answer": relay_answer,
    "parent_context_rule": parent_context_rule,
    "rejection_rule": rejection_rule,
    "model_tiers": lambda turn: ", ".join(turn.flow.model_tiers),
    "limit": lambda turn: turn.feedback_limit,
    "event": lambda turn: _verdict(turn).event,
    "judgement": _judgement,
    "ref": lambda turn: _verdict(turn).requirement_ref,
    "detail": _detail,
    "reason": lambda turn: _detail(turn) or "ohne Begründung",
    "answers_form": lambda turn: ", ".join(
        f'"{name}": "…"' for name in turn.flow.questions_for(turn.state)
    ),
    "questions": lambda turn: "\n".join(
        f"- {n}: {q}"
        for n, q in turn.flow.questions_for(turn.state).items()
    ),
}
"""Platzhalter der Vorlagen, je Name aus der Vorlage."""


# --- Bausteine --------------------------------------------------------


def _finding_classes(turn: TurnInput) -> list[str]:
    """Schließt ohne Leerzeile an die Rollenvorlage an."""
    return finding_class_lines(
        turn.flow, pass_allowed=turn.pass_allowed
    )


def finding_class_lines(flow: Flow, *, pass_allowed: bool) -> list[str]:
    """Klassenzeile für Review-Rollen, stärkste Klasse zuerst; mit der
    Wirkung je Klasse und, wenn PASS zulässig ist, der von PASS."""
    classes = flow.finding_classes
    parts = [
        f"{name} = {classes[name].text} "
        f"({classes[name].verdict}; {classes[name].effect})"
        for name in flow.priority
    ]
    passing = f" PASS: {flow.pass_effect}." if pass_allowed else ""
    return [
        "Befundklassen, stärkste zuerst: " + "; ".join(parts) + "."
        + passing + " Nenne je Befund seine Klasse."
    ]


def _source_refs(turn: TurnInput) -> list[str]:
    if turn.issue.source_refs and not turn.sources:
        raise MissingTurnData("sources")
    return [
        "",
        "Quellenreferenzen:",
        *(f"- {ref_line(source)}" for source in turn.sources),
    ]


def _criteria(turn: TurnInput) -> list[str]:
    return ["", criterion_line(turn.issue)]


def _checks(turn: TurnInput) -> list[str]:
    if turn.checks is None:
        raise MissingTurnData("checks")
    return check_lines(turn.checks)


def _criteria_commands(turn: TurnInput) -> list[str]:
    if turn.checks is None:
        raise MissingTurnData("checks")
    return criteria_command_lines(turn.issue, turn.checks)


def _next_steps(turn: TurnInput) -> list[str]:
    """Folgeschritte laut Ablauf als abschließender Block; nur der Bote
    braucht sie, die Sitzung eines Agenten nicht."""
    if not turn.relay:
        return []
    return [
        "",
        *next_step_lines(
            turn.flow, turn.state, one_line(turn.issue.id), turn.events,
            turn.guards,
        ),
    ]


def next_step_lines(
    flow: Flow,
    state: str,
    bead: str,
    events: Iterable[str] | None = None,
    guards: Collection[str] = frozenset(),
) -> list[str]:
    """Übergabe an den Menschen als Boten: Folgeschritte aus dem
    Ablauf mit eingesetzter Bead-ID; ``events`` beschränkt sie auf die
    Übergänge eines Urteils. Je Ereignis steht die Kante, die die
    Antwort nähme (``guards``: geltende Wächter), mit ihrer Wirkung;
    gilt keine, das Ziel der Eskalation oder der ersten Kante mit
    Abweisung."""
    wanted = None if events is None else set(events)
    lines = [
        f"Hinweis für den Menschen: Zustand {state}; Folgeschritte "
        f"laut {flow.name}.toml (Adapter manual, du trägst sie weiter):"
    ]
    answers: dict[str, None] = {}
    for transition in flow.outgoing(state):
        # Lebenszyklus des Runners und Eskalationen sind keine
        # Antwortmöglichkeiten der bearbeitenden Sitzung.
        if transition.event in {"hold", "answer"}:
            continue
        if transition.escalation is not None:
            continue
        if wanted is not None and transition.event not in wanted:
            continue
        answers[transition.event] = None
    for event in answers:
        choice = choose_answer(
            flow, state, event, set(guards).__contains__,
            escalations=False,
        )
        target = cast(Transition, choice.shown).target
        lines.append(
            f"- {event} → {target}: {answer_effect(choice, bead)}"
        )
    return lines


def _attempt(turn: TurnInput) -> list[str]:
    """Kennung des Versuchs, die die Antwort einer Rolle zurückträgt.
    Leer, wenn nichts wartet oder die Übergabe an den Menschen geht
    (sein Antwortschema kennt kein ``attempt``)."""
    if turn.attempt is None:
        return []
    if addressed_to_human(turn.flow, turn.state):
        return []
    return [render(TEXTS, "attempt-line", attempt=turn.attempt)]


def _reading_hint(turn: TurnInput) -> list[str]:
    if turn.reading_hint is None:
        return []
    return ["", turn.reading_hint]


def _report(turn: TurnInput) -> list[str]:
    """Kompakter Vorlaufbericht (``PRUEFBERICHT …``); leer ohne
    Vorlauf (Prüfgegenstände ohne Code)."""
    report = turn.report
    if report is None:
        return []
    lines = [f"PRUEFBERICHT vorlauf-start={report.started_at}"]
    lines += [format_command_result(item) for item in report.commands]
    lines.append(artifact_line(report))
    if report.partial:
        lines.append(text(TEXTS, "partial-run-note"))
    if report.deferred:
        lines.append(text(TEXTS, "deferred-run-note"))
    lines.append(text(TEXTS, "pass-note"))
    return lines


def _report_followup(turn: TurnInput) -> list[str]:
    report = _report(turn)
    return ["", *report] if report else []


def _guidelines(turn: TurnInput) -> list[str]:
    lines = guideline_lines(turn.guidelines)
    if not lines:
        raise FlowError(
            f"Übergabe in {turn.state}: "
            "Baustein guidelines ohne Inhalt"
        )
    return lines


def _feedback(header: str) -> Callable[[TurnInput], list[str]]:
    def lines(turn: TurnInput) -> list[str]:
        if turn.feedback is None:
            return []
        return ["", text(TEXTS, header), *quoted_lines(turn.feedback)]

    return lines


def _human_note(turn: TurnInput) -> list[str]:
    """Fester Text an den Boten; ein Agent erhält ihn nicht."""
    if not turn.relay:
        return []
    return ["", text(TEXTS, "human-note")]


def _human_decision(turn: TurnInput) -> list[str]:
    """Entscheidung des Menschen aus seiner Antwort am Halt."""
    if turn.decision_text is None:
        raise MissingTurnData("decision_text")
    return [
        "",
        text(TEXTS, "human-decision"),
        *quoted_lines(turn.decision_text),
    ]


def _finding(turn: TurnInput) -> list[str]:
    if turn.finding is None:
        raise MissingTurnData("finding")
    return ["", turn.finding]


def _control(turn: TurnInput) -> list[str]:
    """Vorgeschlagene Prüfsteuerung als Optionen für den nächsten
    Aufruf mit Vorlauf."""
    if not (turn.preflight_args or turn.preflight_skip):
        return []
    argv: list[str] = []
    for option, values in (
        (ARGS_OPTION, turn.preflight_args),
        (SKIP_OPTION, turn.preflight_skip),
    ):
        for name, value in values.items():
            argv += [option, f"{name}={value}"]
    return ["", text(TEXTS, "control-intro"), shlex.join(argv)]


BLOCKS: dict[str, Callable[[TurnInput], Sequence[str]]] = {
    "finding_classes": _finding_classes,
    "parent_sections": parent_sections,
    "source_refs": _source_refs,
    "criteria": _criteria,
    "checks": _checks,
    "criteria_commands": _criteria_commands,
    "named_files": named_file_lines,
    "next_steps": _next_steps,
    "attempt": _attempt,
    "reading_hint": _reading_hint,
    "report": _report,
    "report_followup": _report_followup,
    "guidelines": _guidelines,
    "feedback_review": _feedback("feedback-header-review"),
    "feedback_repair": _feedback("feedback-header"),
    "human_note": _human_note,
    "human_decision": _human_decision,
    "halt_decision": halt_decision,
    "finding": _finding,
    "control": _control,
}
"""Kontextbausteine, je Name aus dem Vokabular des Ablaufs."""


# --- Zuordnung Schritt → Übergabe -------------------------------------


def state_turn(flow: Flow, state: str) -> Turn:
    """Die Übergabe des Zustands laut Ablauf: Vorlage und Kontext."""
    for operation in flow.state(state).operations:
        if operation.turn is not None:
            return operation.turn
    raise FlowError(
        f"{flow.name}.toml: {state} hat keine Übergabevorlage"
    )


# --- Basisgrenze ------------------------------------------------------


def base_fields(
    turn: TurnInput, context: Sequence[str]
) -> list[tuple[str, int]]:
    """Zeichenanteile der veränderlichen Basisteile, ohne Rohwerte;
    welche Teile vorkommen, sagt der Kontext der Übergabe. Der
    Baustein checks zählt als Anteil „Prüfbefehle“."""
    issue = turn.issue
    fields = [
        ("id", len(one_line(issue.id))),
        ("title", len(one_line(issue.title))),
    ]
    fields += parent_section_sizes(issue)
    if "source_refs" in context:
        for index, source in enumerate(turn.sources):
            size = len(ref_line(source))
            fields.append((f"source_refs[{index}]", size))
    if "criteria" in context:
        size = len(criterion_line(issue))
        fields.append(("acceptance_criteria", size))
    if "checks" in context and turn.checks is not None:
        size = sum(len(line) + 1 for line in check_lines(turn.checks))
        fields.append(("Prüfbefehle", size))
    if turn.reading_hint is not None:
        fields.append(("Lesehinweis", len(turn.reading_hint)))
    return fields
