"""Kontingent der Claude-CLI: 5h-Fenster, Ablage je Sitzung und
Erkennung des Limitfehlers.

Claude nennt das Kontingent nur im ``rate_limit_event`` einer Antwort
(``stream-json``). Der Adapter legt den Wert je Sitzung mit Messzeit
ab; ein Limitfehler der CLI wird als Tatsache gemeldet, den Halt
entscheidet die Lauf-Maschine (ki-dev-ablauf-agu).
"""

from __future__ import annotations

import json
import math
import re
from datetime import UTC, datetime
from pathlib import Path

from jsonschema import Draft202012Validator, validators

from .quota_contract import (
    QuotaMeasurement,
    QuotaStatus,
)

# Ablage einer Sitzung. ``measured_at`` fehlt in Ablagen älterer
# Läufe; sie bleiben für ihre eigene Sitzung gültig.
QUOTA_SCHEMA = {
    "type": "object",
    "required": ["used_percent", "resets_at"],
    "properties": {
        "used_percent": {
            "type": "number", "minimum": 0, "maximum": 100,
        },
        "resets_at": {"type": "integer"},
        "measured_at": {"type": "integer", "minimum": 0},
    },
}
# Ganzzahlig heißt hier ``int``: ``4e9`` als Gleitkommazahl wäre in
# Draft 2020-12 ``integer``, verletzt aber den Messvertrag
# (``QuotaMeasurement``).
_QUOTA = validators.extend(
    Draft202012Validator,
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine(
        "integer", lambda _checker, value: type(value) is int
    ),
)(QUOTA_SCHEMA)
# Platzhalter für ``NaN``/``Infinity``: keine Zahl, das Schema lehnt
# ihn am Feldpfad ab.
_NON_FINITE = object()

# Meldung der CLI im Textfeld ``result``, z. B. "You've hit your
# 5-hour limit · resets 3pm (Europe/Berlin)"; jedes Kontolimit.
LIMIT_MESSAGE = re.compile(
    r"You['’]ve hit your (?P<limit>[^\n·]{1,40}?) limit"
    r"(?: · resets (?P<resets>[^\n]{1,80}))?"
)
_FIVE_HOUR = "5-hour"


def five_hour_window(event: dict) -> tuple[float, int] | None:
    """``(used_percent, resets_at)`` aus einem ``rate_limit_event``.

    Nur ``rate_limit_info.unifiedWindows.five_hour`` mit
    ``utilization`` (Anteil, endlich, ≥ 0) und ganzzahligem
    ``resetsAt``; sonst kein Messwert. Ein Anteil über 1 heißt Limit
    überschritten und ergibt 100 %.
    """
    window = event.get("rate_limit_info")
    for key in ("unifiedWindows", "five_hour"):
        if not isinstance(window, dict):
            return None
        window = window.get(key)
    if not isinstance(window, dict):
        return None
    share = window.get("utilization")
    resets_at = window.get("resetsAt")
    if (
        type(share) not in (int, float)
        or not math.isfinite(share)
        or share < 0
        or type(resets_at) is not int
    ):
        return None
    return min(100.0, float(share) * 100), resets_at


def account_limit(
    text: str, window: tuple[float, int] | None
) -> tuple[bool, str | None]:
    """Ob ``text`` (Feld ``result`` eines gescheiterten Turns) einen
    Limitfehler meldet, und wann das Limit zurückgesetzt wird.

    Beim 5h-Limit mit Messwert gilt dessen ``resetsAt`` als ISO-8601
    in UTC, sonst der Rücksetztext der CLI (unverändert, nicht in
    eine Zeit umgerechnet), sonst ``None``.
    """
    match = LIMIT_MESSAGE.search(text)
    if match is None:
        return False, None
    if match["limit"] == _FIVE_HOUR and window is not None:
        resets = datetime.fromtimestamp(window[1], tz=UTC)
        return True, resets.isoformat()
    return True, (match["resets"] or "").strip() or None


def store_quota(
    path: Path, window: tuple[float, int], measured_at: int
) -> None:
    value = {
        "used_percent": window[0],
        "resets_at": window[1],
        "measured_at": measured_at,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def read_quota(path: Path, now: float) -> QuotaMeasurement:
    """Abgelegter 5h-Wert einer Sitzung; ``PENDING`` ohne Ablage oder
    nach abgelaufenem Fenster. Der Wert der eigenen Sitzung gilt mit
    oder ohne ``measured_at`` und ohne Altersprüfung."""
    try:
        value = _load(path)
    except FileNotFoundError:
        return QuotaMeasurement(
            QuotaStatus.PENDING,
            detail="noch kein Turn; Messung nach dem ersten",
        )
    except (OSError, ValueError) as exc:
        return QuotaMeasurement(
            QuotaStatus.UNAVAILABLE, detail=str(exc)
        )
    invalid = _invalid_field(value)
    if invalid is not None:
        return QuotaMeasurement(
            QuotaStatus.UNAVAILABLE,
            detail=f"Messwertdatei ungueltig: {invalid}",
        )
    if value["resets_at"] <= now:
        return QuotaMeasurement(
            QuotaStatus.PENDING,
            detail="5h-Fenster abgelaufen; Messung nach dem Turn",
        )
    return QuotaMeasurement(
        QuotaStatus.MEASURED,
        used_percent=value["used_percent"],
        resets_at=value["resets_at"],
    )


def latest_account_quota(
    quota_dir: Path, now: float
) -> QuotaMeasurement:
    """Jüngste gültige Ablage einer Sitzung desselben Kontos als
    ``ACCOUNT``; ``PENDING`` ohne solche Ablage.

    Nur Ablagen mit ``measured_at`` und offenem Fenster
    (``resets_at`` > ``now``) zählen; die Dateizeit zählt nicht.
    Unlesbare und schemaverletzende Ablagen werden übersprungen,
    ``detail`` nennt nur ihre Anzahl.
    """
    best: dict | None = None
    invalid = 0
    for path in sorted(quota_dir.glob("*.json")):
        try:
            value = _load(path)
        except (OSError, ValueError):
            invalid += 1
            continue
        if _invalid_field(value) is not None:
            invalid += 1
            continue
        if "measured_at" not in value or value["resets_at"] <= now:
            continue
        if best is None or value["measured_at"] > best["measured_at"]:
            best = value
    skipped = ""
    if invalid:
        skipped = f"; {invalid} ungueltige Ablagen uebersprungen"
    if best is None:
        return QuotaMeasurement(
            QuotaStatus.PENDING,
            detail=f"kein frischer kontoweiter Messwert{skipped}",
        )
    return QuotaMeasurement(
        QuotaStatus.ACCOUNT,
        used_percent=best["used_percent"],
        resets_at=best["resets_at"],
        measured_at=best["measured_at"],
        detail=f"Messwert einer anderen Sitzung des Kontos{skipped}",
    )


def _load(path: Path) -> object:
    return json.loads(
        path.read_text(encoding="utf-8"),
        parse_constant=lambda _name: _NON_FINITE,
    )


def _invalid_field(value: object) -> str | None:
    """Feldpfad des ersten Schemafehlers, ohne Rohwert; ``None``:
    gültige Ablage."""
    errors = sorted(
        _QUOTA.iter_errors(value), key=lambda error: error.json_path
    )
    if not errors:
        return None
    error = errors[0]
    path = list(error.absolute_path)
    if error.validator == "required" and isinstance(value, dict):
        path += [
            key for key in QUOTA_SCHEMA["required"] if key not in value
        ][:1]
    return "/".join(str(part) for part in path) or "(Wurzel)"
