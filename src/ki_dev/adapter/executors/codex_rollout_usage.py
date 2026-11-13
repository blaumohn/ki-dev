"""Verbrauchsmetadaten der Codex-Rollouts, ohne Gesprächsinhalte.

Eine beim Abbruch noch laufende Modellantwort steht nicht im Rollout:
Gemessen wird nur der Stand bis zum letzten token_count. Das Kontingent
misst weiterhin measure_quota.
"""

from __future__ import annotations

import json
from pathlib import Path

from .codex_sessions import list_session_rollouts

_FIELDS = ("input_tokens", "cached_input_tokens", "output_tokens")


def _rows(path: Path):
    with path.open("rb") as handle:
        for number, line in enumerate(handle, 1):
            try:
                row = json.loads(line)
                if not isinstance(row, dict):
                    raise ValueError
                if not isinstance(row.get("payload"), dict):
                    raise ValueError
            except (ValueError, UnicodeError):
                raise ValueError(
                    f"Codex-Rollout: ungueltige Zeile {number}"
                ) from None
            yield number, row


def session_total(path: Path) -> dict | None:
    """Letzter kumulativer token_count-Stand, sonst None.

    Fehler nennen nur die Zeilennummer, niemals den Rohinhalt.
    """
    latest = None
    for number, row in _rows(path):
        payload = row["payload"]
        if (
            row.get("type") != "event_msg"
            or payload.get("type") != "token_count"
        ):
            continue
        info = payload.get("info")
        if info is None:
            continue
        total = (
            info.get("total_token_usage")
            if isinstance(info, dict) else None
        )
        if (
            not isinstance(total, dict)
            or any(
                type(total.get(key)) is not int or total[key] < 0
                for key in _FIELDS
            )
            or total["cached_input_tokens"] > total["input_tokens"]
        ):
            raise ValueError(
                f"Codex-Rollout: ungueltiger Verbrauch, Zeile {number}"
            )
        latest = {key: total[key] for key in _FIELDS}
    return latest


def new_exec_rollouts(root: Path, before: set[Path]) -> list[Path]:
    """Neue Rollouts mit session_meta.originator codex_exec."""
    found = []
    for _, path in list_session_rollouts(root):
        if path in before:
            continue
        for _, row in _rows(path):
            if row.get("type") == "session_meta":
                if row["payload"].get("originator") == "codex_exec":
                    found.append(path)
                break
    return found
