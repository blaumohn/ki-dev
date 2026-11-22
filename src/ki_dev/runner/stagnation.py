"""Stillstand bei wiederholt verletzten Abnahmekriterien erkennen."""

from __future__ import annotations

from ki_dev.flow.model import Verdict
from ki_dev.run_store import RunStore
from ki_dev.runner.call_ledger import recorded_usage


def stagnation_reason(
    store: RunStore,
    *,
    verdict: str,
    requirement_ref: str | None,
    limit: int,
) -> str | None:
    """Erkenne eine ununterbrochene Folge von CHANGES an derselben
    Abnahmekriteriums-Referenz.

    Der Aufrufer persistiert die aktuelle Entscheidung immer VOR
    diesem Aufruf (siehe ``RunRuntime._accept_artifact``); ``verdict``
    und ``requirement_ref`` beschreiben also dieselbe Entscheidung, die
    bereits als juengste Nachricht in ``store.load_messages()`` steht.
    ``limit`` zaehlt deshalb inklusive dieser aktuellen Entscheidung:
    ``max_stagnant_changes=3`` haelt beim dritten CHANGES in Folge an
    derselben Referenz an, nicht erst beim vierten.

    Fortschritt bedeutet eine geloeste oder gewechselte Referenz, nicht
    dieselbe geaenderte Datei oder ein groesserer Diff: jede andere
    Urteil oder ein anderes ``requirement_ref`` unterbricht die Serie.
    Persistierte Nachrichten ueberleben Resume und Sitzungswechsel,
    daher wird die Serie nicht durch einen Neustart zurueckgesetzt.
    """
    if verdict != Verdict.CHANGES or not requirement_ref:
        return None
    streak = 0
    for message in reversed(store.load_messages()):
        if (
            message.get("verdict") != Verdict.CHANGES
            or message.get("requirement_ref") != requirement_ref
        ):
            break
        streak += 1
    if streak < limit:
        return None
    tokens, cost = recorded_usage(store)
    return (
        f"Stillstand: {requirement_ref} bleibt seit {streak} "
        "Korrekturrunden in Folge verletzt (bisheriger Verbrauch "
        f"{tokens} Tokens, {cost:g} USD); Ursache/Loesungsansatz vor "
        "weiterem Bau klaeren."
    )
