"""Endzustand des ersten Agentenaufrufs aus der Startausgabe prüfen."""

import json
import re
import sys
from pathlib import Path

from jsonschema import Draft202012Validator

END_STATE_SCHEMA = {
    "type": "object",
    "required": ["run_id", "status", "state", "reason"],
    "properties": {
        "run_id": {"type": "string"},
        "status": {"const": "paused_interactive"},
        "state": {"const": "implement"},
        "reason": {
            "type": "string",
            "pattern": "claude: in dieser Prüfung nicht verfügbar",
        },
    },
}


def check(text: str, run_id: str) -> None:
    """Den Halt am Platzhalter des ersten Agentenaufrufs prüfen."""
    start = re.search(r"^\{$", text, re.MULTILINE)
    if start is None:
        raise ValueError("Endzustand des Starts fehlt in der Ausgabe")
    result, _ = json.JSONDecoder().raw_decode(text, start.start())
    schema = {
        **END_STATE_SCHEMA,
        "properties": {
            **END_STATE_SCHEMA["properties"],
            "run_id": {"const": run_id},
        },
    }
    if not Draft202012Validator(schema).is_valid(result):
        raise ValueError(
            f"Start endet mit {result!r}, nicht am ersten Agentenaufruf"
        )


def main() -> None:
    try:
        text = Path(sys.argv[1]).read_text(encoding="utf-8")
        check(text, sys.argv[2])
    except (ValueError, OSError) as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()
