"""Grenzwerte eines Laufs als Daten (Regel 4: Grenzwert =
Profil-Daten).

``limits`` hat drei Teile: ``run`` (laufweit) und ``role`` (je Rolle
des Ablaufs) mit Standardwerten und Schema des Gerüsts, ``flow`` mit
Standardwerten und Schema des Pakets. Der Ausführer setzt sie beim
Start einmal (:func:`resolve`), speichert sie im Datensatz, und das
Modell liest sie (``RunModel.limits``); verglichen wird in Wächtern.
``max_agent_calls`` gilt für den ganzen Lauf. Ohne Angabe leitet
:func:`resolve` den Wert aus dem Ablauf ab:
:data:`AGENT_CALLS_PER_PHASE` je Phase.
``max_context_tokens`` gilt je Sitzung: Gemessen wird die Sitzung, die
den nächsten Aufruf bearbeitet.
Der Grund einer erreichten Grenze endet mit ihrem Profilschlüssel;
gebildet wird er dort, wo die Grenze gelesen wird
(:func:`ki_dev.runner.limit_keys.profile_limit`).
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping

from ki_dev.flow.binding import BindingError, validate
from ki_dev.runner.limit_keys import RUN, profile_limit

RUN_DEFAULTS = {
    "max_steps": 1000,
    "max_fresh_tokens": 1_000_000,
    "max_claude_cost_usd": 3.0,
    "min_remaining_percent": 10.0,
    "process_retries": 3,
    "protocol_attempts": 3,
    # Höchstalter eines kontoweiten Kontingentwerts (Sekunden)
    "claude_quota_max_age_s": 1800,
    # Aufruf ohne Kontingentmesswert: "run" (mit Vermerk) oder "halt"
    "unmeasured_quota": "run",
    # Höchste Summe der Wartezeit auf Zurücksetzungen; 0: Halt
    "quota_wait_max_s": 0,
}
QUOTA_WAIT_MARGIN_S = 60
"""Zuschlag in Sekunden nach der Fensterzurücksetzung."""
AGENT_CALLS_PER_PHASE = 6
"""Standard für ``max_agent_calls`` je Phase eines Ablaufs: write,
review und zwei Korrekturrunden."""
CALL_DEFAULTS = {
    "max_turns": 12,
    "max_budget_usd": 1.0,
    "max_context_tokens": 80_000,
    "max_usage_delta_percentage_points": 20.0,
}
"""Grenzwerte, die jeder Aufruf eines Executors erhält."""
ROLE_DEFAULTS = {**CALL_DEFAULTS, "max_context_pauses": 2}
EMPTY_FLOW_SCHEMA = {"type": "object", "additionalProperties": False}
"""Schema der Ablaufgrenzen eines Pakets ohne eigene Grenzen."""

COUNT = {"type": "integer", "minimum": 1}
PERCENT = {"type": "number", "minimum": 0, "exclusiveMaximum": 100}
POSITIVE = {"type": "number", "exclusiveMinimum": 0}
UNMEASURED_QUOTA = {"enum": ["run", "halt"]}
RUN_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": [*RUN_DEFAULTS, "max_agent_calls"],
    "properties": {
        "max_steps": COUNT,
        "max_agent_calls": COUNT,
        "max_fresh_tokens": COUNT,
        "max_claude_cost_usd": POSITIVE,
        "min_remaining_percent": PERCENT,
        "process_retries": COUNT,
        "protocol_attempts": COUNT,
        "claude_quota_max_age_s": COUNT,
        "unmeasured_quota": UNMEASURED_QUOTA,
        "quota_wait_max_s": {"type": "integer", "minimum": 0},
    },
}
ROLE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": list(ROLE_DEFAULTS),
    "properties": {
        "max_turns": COUNT,
        "max_budget_usd": POSITIVE,
        "max_context_tokens": COUNT,
        "max_context_pauses": {"type": "integer", "minimum": 0},
        # wie TurnBudget: in (0, 100] Prozentpunkten
        "max_usage_delta_percentage_points": {
            "type": "number",
            "exclusiveMinimum": 0,
            "maximum": 100,
        },
    },
}


def resolve(
    given: Mapping,
    roles: Iterable[str],
    flow_defaults: Mapping,
    flow_schema: Mapping,
    *,
    phases: int,
) -> dict:
    """``given`` mit den Standardwerten aufgefüllt und geprüft. Ein
    Fehler nennt den Pfad (``limits.run.foo``), nie den Wert.
    ``phases`` ist die Phasenzahl des Ablaufs (mindestens 1)."""
    if phases < 1:
        raise ValueError("phases: mindestens 1")
    roles = sorted(set(roles))
    _known(given, ("run", "role", "flow"), "limits")
    run_defaults = {
        **RUN_DEFAULTS,
        "max_agent_calls": AGENT_CALLS_PER_PHASE * phases,
    }
    run = _part(given, "run", run_defaults, "limits")
    flow = _part(
        given, "flow", flow_defaults, "limits",
        flow_schema.get("properties", {}),
    )
    role_given = _object(given.get("role", {}), "limits.role")
    _known(role_given, roles, "limits.role")
    role = {
        name: _part(role_given, name, ROLE_DEFAULTS, "limits.role")
        for name in roles
    }
    limits = {"run": run, "role": role, "flow": flow}
    validate(limits, _schema(roles, flow_schema), "limits")
    _finite(limits, "limits")
    return limits


def _part(
    given: Mapping, name: str, defaults: Mapping, where: str,
    optional: Iterable[str] = (),
) -> dict:
    """Teil ``name`` mit Standardwerten; bekannt sind die Schlüssel der
    Standardwerte und ``optional`` (Grenzen ohne Standardwert)."""
    values = _object(given.get(name, {}), f"{where}.{name}")
    _known(values, {*defaults, *optional}, f"{where}.{name}")
    return {**defaults, **values}


def _object(value: object, where: str) -> Mapping:
    if not isinstance(value, Mapping):
        raise BindingError(f"{where}: type")
    return value


def _known(values: Mapping, names: Iterable[str], where: str) -> None:
    """Unbekannte Schlüssel mit ihrem Pfad melden (das Schema nennt
    bei ``additionalProperties`` nur das umgebende Objekt)."""
    unknown = sorted(set(map(str, values)) - set(names))
    if unknown:
        raise BindingError(
            f"{where}.{unknown[0]}: additionalProperties"
        )


def _finite(value: object, where: str) -> None:
    """JSON Schema lässt inf und nan durch; Grenzen sind endlich."""
    if isinstance(value, Mapping):
        for key, item in value.items():
            _finite(item, f"{where}.{key}")
    elif isinstance(value, float) and not math.isfinite(value):
        raise BindingError(f"{where}: finite")


def _schema(roles: list[str], flow_schema: Mapping) -> dict:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["run", "role", "flow"],
        "properties": {
            "run": RUN_SCHEMA,
            "role": {
                "type": "object",
                "additionalProperties": False,
                "required": roles,
                "properties": dict.fromkeys(roles, ROLE_SCHEMA),
            },
            "flow": dict(flow_schema),
        },
    }


MEASUREMENT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["role"],
    "properties": {
        "role": {"type": "string", "minLength": 1},
        "context": {"type": ["integer", "null"], "minimum": 0},
        "quota_left": {
            "type": ["number", "null"],
            "minimum": 0,
            "maximum": 100,
        },
        "quota_delta": {"type": ["number", "null"], "minimum": 0},
        "quota_unmeasured": {"type": "boolean"},
        "quota_age_s": {"type": ["integer", "null"], "minimum": 0},
        # Unix-Sekunden: Zurücksetzung des Fensters und Messzeit
        "quota_resets_at": {"type": ["integer", "null"]},
        "measured_at": {"type": "integer"},
        "calls": {"type": ["integer", "null"], "minimum": 0},
        "tokens": {"type": ["integer", "null"], "minimum": 0},
        "cost_usd": {"type": ["number", "null"], "minimum": 0},
        "gaps": {
            "type": "array",
            "items": {"type": "string", "minLength": 1},
        },
        # Kennungen beendeter Aufrufe mit unbekanntem Verbrauch
        "unknown_usage_calls": {
            "type": "array",
            "items": {"type": "string", "minLength": 1},
        },
    },
}
"""Nutzlast des Ereignisses ``measured``. Ein Feld ``None`` (oder
fehlend) ist nicht gemessen: der Executor deklariert die Messung
nicht."""


def role_limits(limits: Mapping, role: str) -> tuple[Mapping, str]:
    """Grenzen der Rolle und ihr Profilpfad; eine Rolle ohne eigene
    Grenzen (nicht im Ablauf) hat die Standardwerte, ihr Pfad bleibt
    ``limits.role.ROLLE``."""
    own = limits["role"].get(role, ROLE_DEFAULTS)
    return own, f"limits.role.{role}"


def limit_reasons(measurement: Mapping, limits: Mapping) -> list[str]:
    """Alle erreichten Grenzen, keine Kurzschlussauswertung; leer,
    wenn die Messung unter allen Grenzen liegt. Rein."""
    run = limits["run"]
    role = measurement["role"]
    own, own_path = role_limits(limits, role)
    delta = measurement.get("quota_delta")
    calls = measurement.get("calls")
    tokens = measurement.get("tokens")
    cost = measurement.get("cost_usd")
    context = context_reason(measurement, limits)
    reasons = [] if context is None else [context]
    unmeasured = quota_unmeasured(measurement, run)
    if unmeasured:
        mode, key = profile_limit(run, RUN, "unmeasured_quota")
        if mode == "halt":
            reasons.append(
                f"Kontingent ungemessen für {role}: kein frischer "
                f"Messwert{key}"
            )
    reserve = reserve_reason(measurement, limits)
    if reserve is not None:
        reasons.append(reserve)
    allowed, key = profile_limit(
        own, own_path, "max_usage_delta_percentage_points"
    )
    if delta is not None and delta >= allowed:
        reasons.append(
            f"Aufgaben-Delta-Budget erreicht für {role}: beobachteter "
            f"kontoweiter Verbrauch seit Rollenbaseline im aktuellen "
            f"Fenster {delta:g} Prozentpunkte >= Budget "
            f"{allowed:g}{key}"
        )
    if calls is not None:
        allowed, key = profile_limit(run, RUN, "max_agent_calls")
        if calls >= allowed:
            reasons.append(f"Aufrufgrenze erreicht: {calls}{key}")
    if tokens is not None:
        allowed, key = profile_limit(run, RUN, "max_fresh_tokens")
        if tokens >= allowed:
            reasons.append(f"Token-Grenze erreicht: {tokens}{key}")
    if cost is not None:
        allowed, key = profile_limit(run, RUN, "max_claude_cost_usd")
        if cost >= allowed:
            reasons.append(
                f"Claude-Kostengrenze erreicht: {cost:g} USD{key}"
            )
    reasons.extend(
        f"Messwert {name} ist nicht endlich; kein Aufruf ohne Nachweis"
        for name in ("quota_left", "quota_delta", "cost_usd")
        if _nonfinite(measurement.get(name))
    )
    reasons.extend(measurement.get("gaps") or ())
    return reasons


def context_reason(
    measurement: Mapping, limits: Mapping
) -> str | None:
    """Grund der erreichten Kontextgrenze, sonst ``None``. Rein."""
    role = measurement["role"]
    context = measurement.get("context")
    if context is None:
        return None
    own, own_path = role_limits(limits, role)
    allowed, key = profile_limit(own, own_path, "max_context_tokens")
    if context < allowed:
        return None
    return (
        f"Kontextgrenze erreicht für {role}: gemessen {context} "
        f">= Grenze {allowed}{key}"
    )


def reserve_reason(
    measurement: Mapping, limits: Mapping
) -> str | None:
    """Grund der unterschrittenen Kontingentreserve, sonst ``None``;
    ein ungemessener Aufruf unterschreitet sie nicht. Rein."""
    run = limits["run"]
    left = measurement.get("quota_left")
    if quota_unmeasured(measurement, run) or left is None:
        return None
    reserve, key = profile_limit(run, RUN, "min_remaining_percent")
    if not left < reserve:
        return None
    return (
        f"Kontingentreserve unterschritten für {measurement['role']}: "
        f"{left:g} % < {reserve:g} %{key}"
    )


def quota_wait_s(
    measurement: Mapping, limits: Mapping, waited_s: int
) -> int | None:
    """Sekunden ab ``measured_at`` bis :data:`QUOTA_WAIT_MARGIN_S`
    nach der Zurücksetzung, wenn allein die Kontingentreserve greift
    und die Wartezeit samt ``waited_s`` in ``quota_wait_max_s`` passt;
    sonst ``None``, auch immer bei ``quota_wait_max_s = 0``. Rein."""
    allowed = limits["run"]["quota_wait_max_s"]
    reason = reserve_reason(measurement, limits)
    if allowed == 0 or reason is None:
        return None
    if limit_reasons(measurement, limits) != [reason]:
        return None
    wait = reset_wait_s(measurement)
    if wait is None or waited_s + wait > allowed:
        return None
    return wait


def reset_wait_s(measurement: Mapping) -> int | None:
    """Sekunden ab ``measured_at`` bis :data:`QUOTA_WAIT_MARGIN_S`
    nach der Zurücksetzung, ohne Blick auf Grenzen; ``None``, wenn
    eine der beiden Zeiten fehlt. Rein."""
    resets_at = measurement.get("quota_resets_at")
    measured_at = measurement.get("measured_at")
    if resets_at is None or measured_at is None:
        return None
    return max(0, resets_at + QUOTA_WAIT_MARGIN_S - measured_at)


def quota_notes(measurement: Mapping, limits: Mapping) -> list[str]:
    """Vermerke ohne Halt: ein ungemessener Aufruf unter
    ``unmeasured_quota = run``. Rein."""
    run = limits["run"]
    if (
        quota_unmeasured(measurement, run)
        and run["unmeasured_quota"] == "run"
    ):
        return [
            f"Kontingent ungemessen für {measurement['role']}; Aufruf "
            "ohne Messwert (unmeasured_quota = run)"
        ]
    return []


def quota_unmeasured(measurement: Mapping, run: Mapping) -> bool:
    """Kein gültiger Kontingentwert: der Adapter meldet ungemessen,
    oder der kontoweite Ersatzwert ist älter als
    ``claude_quota_max_age_s``. Die Laufgrenzen werden nur gelesen,
    wenn die Messung die Felder trägt."""
    if measurement.get("quota_unmeasured"):
        return True
    age = measurement.get("quota_age_s")
    return age is not None and age > run["claude_quota_max_age_s"]


def _nonfinite(value: object) -> bool:
    """JSON Schema lässt inf und nan durch, und ein Vergleich mit nan
    ist immer falsch: ohne Prüfung bestünde die Messung."""
    return isinstance(value, float) and not math.isfinite(value)
