"""Schemata und bereinigte Validierungsfehler für Claude-Transkripte."""

from jsonschema import Draft202012Validator

from .session_transcript import TEXT_SCHEMA, TranscriptError

_STRING = {"type": "string", "minLength": 1}
SDK_INPUT = Draft202012Validator(
    {
        "required": ["turnOrigin", "promptSource"],
        "not": {"required": ["origin"]},
        "properties": {
            "isSidechain": {"const": False},
            "turnOrigin": {"const": "sdk"},
            "promptSource": {"const": "sdk"},
            "message": {
                "required": ["role"],
                "properties": {
                    "role": {"const": "user"},
                    "content": {"type": "string"},
                },
            },
        },
    }
)
_BLOCK = {
    "type": "object",
    "required": ["type"],
    "properties": {"type": _STRING, "text": {"type": "string"}},
    "allOf": [
        {
            "if": {"properties": {"type": {"const": "text"}}},
            "then": {"required": ["text"]},
        }
    ],
}
ENVELOPE = Draft202012Validator(
    {
        "type": "object",
        "required": ["type"],
        "properties": {
            "type": _STRING,
            "uuid": _STRING,
            "parentUuid": {"type": ["string", "null"]},
            "isSidechain": {"type": "boolean"},
            "isMeta": {"type": "boolean"},
            "isApiErrorMessage": {"type": "boolean"},
        },
    }
)
MESSAGE = Draft202012Validator(
    {
        "type": "object",
        "required": [
            "uuid",
            "parentUuid",
            "sessionId",
            "isSidechain",
            "message",
        ],
        "properties": {
            "sessionId": _STRING,
            "timestamp": _STRING,
            "origin": {
                "type": "object",
                "required": ["kind"],
                "properties": {"kind": _STRING},
            },
            "turnOrigin": _STRING,
            "promptSource": _STRING,
            # Modellangaben sind optional; vorhanden nie Leertext.
            "effort": TEXT_SCHEMA,
            "message": {
                "type": "object",
                "required": ["role", "content"],
                "properties": {
                    "role": {"enum": ["user", "assistant"]},
                    "model": TEXT_SCHEMA,
                    "id": TEXT_SCHEMA,
                    "stop_reason": {"type": ["string", "null"]},
                    "content": {
                        "oneOf": [
                            {"type": "string"},
                            {"type": "array", "items": _BLOCK},
                        ]
                    },
                },
            },
        },
    }
)
# Belegte technische Herkunft; ein XML-Tag allein ist kein Nachweis.
# Aeltere Claude-Versionen schreiben turnOrigin nicht; die Herkunft
# belegen dann origin.kind und promptSource allein.
TASK_NOTIFICATION = Draft202012Validator(
    {
        "required": ["origin", "promptSource"],
        "properties": {
            "origin": {
                "properties": {"kind": {"const": "task-notification"}}
            },
            "turnOrigin": {"const": "task_notification"},
            "promptSource": {"const": "system"},
            "message": {"properties": {"content": {"type": "string"}}},
        },
    }
)

# Geplanter Weckruf (/loop, ab Claude-CLI 2.1.357): Der Text stammt
# vom Zeitplan, nicht aus einer Eingabe. turnOrigin "scheduled" allein
# belegt nichts; erst scheduledTaskId und das Fehlen von origin und
# promptSource kennzeichnen die Zeile.
SCHEDULED_PROMPT = Draft202012Validator(
    {
        "required": ["turnOrigin", "scheduledTaskId"],
        "properties": {
            "turnOrigin": {"const": "scheduled"},
            "scheduledTaskId": _STRING,
            "message": {"properties": {"content": {"type": "string"}}},
        },
        "not": {
            "anyOf": [
                {"required": ["origin"]},
                {"required": ["promptSource"]},
            ]
        },
    }
)

# Zusammenfassung nach einer Kontextverdichtung: Claude schreibt sie als
# user-Zeile mit beiden Kennzeichen. Ab Claude-CLI 2.1.331 beschreibt
# turnOrigin den Zug der Verdichtung und belegt keine menschliche
# Herkunft der Zeile: human (Eingabe), task_notification
# (Aufgabenmeldung) oder peer (Nachricht einer anderen Sitzung).
COMPACT_SUMMARY = Draft202012Validator(
    {
        "required": ["isCompactSummary", "isVisibleInTranscriptOnly"],
        "properties": {
            "isCompactSummary": {"const": True},
            "isVisibleInTranscriptOnly": {"const": True},
            "turnOrigin": {
                "enum": ["human", "task_notification", "peer"]
            },
            "message": {"properties": {"content": {"type": "string"}}},
        },
        "not": {
            "anyOf": [
                {"required": ["origin"]},
                {"required": ["promptSource"]},
            ]
        },
    }
)

# Claude protokolliert lokale Bash-Eingaben und -Ausgaben getrennt.
# Nur die Ausgabe trägt turnOrigin. Keine Zeile trägt promptSource.
BASH_COMMAND = Draft202012Validator(
    {
        "not": {
            "anyOf": [
                {"required": ["origin"]},
                {"required": ["promptSource"]},
            ]
        },
        "oneOf": [
            {
                "not": {"required": ["turnOrigin"]},
                "properties": {
                    "message": {
                        "properties": {
                            "content": {
                                "type": "string",
                                "pattern": (
                                    r"^<bash-input>[\s\S]*</bash-input>$"
                                ),
                            }
                        }
                    }
                },
            },
            {
                "required": ["turnOrigin"],
                "properties": {
                    "turnOrigin": {"const": "human"},
                    "message": {
                        "properties": {
                            "content": {
                                "type": "string",
                                "pattern": (
                                    r"^<bash-stdout>[\s\S]*</bash-stdout>"
                                    r"<bash-stderr>[\s\S]*</bash-stderr>$"
                                ),
                            }
                        }
                    },
                },
            },
        ],
    }
)

# Eingaben, die während einer laufenden Antwort ankommen, schreibt
# Claude nicht als user-Zeile, sondern als Anhang ``queued_command``.
# Nur ``origin.kind`` und ``commandMode`` belegen eine getippte Eingabe.
QUEUED_COMMAND = Draft202012Validator(
    {
        "type": "object",
        "required": ["sessionId", "isSidechain", "attachment"],
        "properties": {
            "sessionId": _STRING,
            "timestamp": _STRING,
            "attachment": {
                "type": "object",
                "required": ["prompt"],
                "properties": {
                    "prompt": {"type": "string"},
                    "commandMode": _STRING,
                    "origin": {
                        "type": "object",
                        "required": ["kind"],
                        "properties": {"kind": _STRING},
                    },
                },
            },
        },
    }
)
QUEUED_HUMAN_PROMPT = Draft202012Validator(
    {
        "required": ["attachment"],
        "properties": {
            "attachment": {
                "required": ["origin", "commandMode"],
                "properties": {
                    "origin": {
                        "properties": {"kind": {"const": "human"}}
                    },
                    "commandMode": {"const": "prompt"},
                },
            }
        },
    }
)

# Menschliche Eingabe an beliebiger Stelle einer Sitzung: getippte
# user-Zeile oder Anhang aus der Warteschlange, beide mit
# ``origin.kind=human``. Der Sitzungsfilter erkennt daran, dass eine
# SDK-gestartete Sitzung später einen Menschen gesehen hat.
_HUMAN_ORIGIN = {
    "type": "object",
    "required": ["kind"],
    "properties": {"kind": {"const": "human"}},
}
HUMAN_INPUT = Draft202012Validator(
    {
        "type": "object",
        "anyOf": [
            {
                "required": ["type", "origin"],
                "properties": {
                    "type": {"const": "user"},
                    "origin": _HUMAN_ORIGIN,
                },
            },
            {
                "required": ["type", "attachment"],
                "properties": {
                    "type": {"const": "attachment"},
                    "attachment": {
                        "type": "object",
                        "required": ["type", "origin"],
                        "properties": {
                            "type": {"const": "queued_command"},
                            "origin": _HUMAN_ORIGIN,
                        },
                    },
                },
            },
        ],
    }
)

# Explizites null kennzeichnet laufende oder unterbrochene Antworten.
ASSISTANT_TEXT_PHASES = {
    "end_turn": "final",
    "tool_use": "commentary",
    None: "commentary",
}
ASSISTANT_TEXT = Draft202012Validator(
    {
        "type": "object",
        "required": ["stop_reason"],
        "properties": {
            "stop_reason": {"enum": list(ASSISTANT_TEXT_PHASES)},
        },
    }
)


def validate_record(validator, entry: object, number: int) -> None:
    error = next(validator.iter_errors(entry), None)
    if error is None:
        return
    # Nur Schemapfade; niemals error.message/instance.
    path = (
        ".".join(str(part) for part in error.absolute_path) or "<root>"
    )
    rule = error.validator
    if rule == "required":
        missing = [
            key
            for key in error.validator_value
            if key not in error.instance
        ]
        rule = f"fehlt: {', '.join(missing)}"
    raise line_error(number, f"ungueltiges Feld {path} ({rule})")


def line_error(line: int, problem: str) -> TranscriptError:
    return TranscriptError((f"Zeile {line}: {problem}",))
