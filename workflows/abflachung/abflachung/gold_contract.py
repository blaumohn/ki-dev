"""Verträge des Ablaufs trennung: Parameter, Markierung, Gold, Bericht.

Diagnosen nennen Datei, Zeile oder Feldpfad wie
:func:`.contract.check`, nie Nachrichtentext.
"""

from __future__ import annotations

from jsonschema import Draft202012Validator

from .contract import MESSAGE_SCHEMA, ContractError

RESULTS = ("bestanden", "nicht_bestanden", "nenner_null")
MARKERS = ("fremd_anfang", "fremd_ende", "selbst_anfang", "selbst_ende")

_ID = MESSAGE_SCHEMA["properties"]["kennung"]
_COUNT = {"type": "integer", "minimum": 0}
_PATH = {"type": "string", "pattern": r"\S"}
_MARK = {"type": "string", "pattern": r"^\S+$"}
_SHARE = {"type": ["number", "null"], "minimum": 0, "maximum": 1}
_MEDIAN = {"type": ["number", "null"], "minimum": 0}
_DISTANCE = {"type": ["integer", "null"], "minimum": 0}
_RANGES = {
    "type": "array",
    "items": {
        "type": "array",
        "prefixItems": [_COUNT, _COUNT],
        "minItems": 2,
        "maxItems": 2,
    },
}


def _object(properties: dict, *, open_: bool = False) -> dict:
    return {
        "type": "object",
        "additionalProperties": open_,
        "required": list(properties),
        "properties": properties,
    }


MARKING_SCHEMA = _object(
    {"abflachung": _PATH, "vorlage": _PATH}
    | dict.fromkeys(MARKERS, _MARK)
)
TEMPLATE_PARAMS_SCHEMA = MARKING_SCHEMA | {"additionalProperties": True}
MEASURE_PARAMS_SCHEMA = _object(
    {
        "abschnitte": _PATH,
        "bericht": _PATH,
        "satz_woerter": {"type": "integer", "minimum": 1},
        "fremd_als_eigen_max": _COUNT,
        "ausbeute_min": {"type": "number", "minimum": 0, "maximum": 1},
    },
    open_=True,
)
GOLD_SCHEMA = _object(
    {"kennung": _ID, "fremd": _RANGES, "selbstzitat": _RANGES}
)
_BOUNDARIES = _object(
    {
        "grenzen": _COUNT,
        "median": _MEDIAN,
        "hoechstwert": _DISTANCE,
        "ohne_gegenstueck": _COUNT,
    }
)
_NUMBERS = _object(
    {
        "zeichen": _COUNT,
        "fremd_als_eigen": _object(
            {"anzahl": _COUNT, "stellen": _COUNT, "zeichen": _COUNT}
        ),
        "ausbeute": _object(
            {"zeichen": _COUNT, "erkannt": _COUNT, "anteil": _SHARE}
        ),
        "selbstzitate": _object(
            {
                "anzahl": _COUNT,
                "zeichen": _COUNT,
                "erkannt": _COUNT,
                "ausbeute": _SHARE,
            }
        ),
        "anteil_unklar": _SHARE,
        "grenzabstand": _object(
            {"fremd": _BOUNDARIES, "selbstzitat": _BOUNDARIES}
        ),
    }
)
REPORT_SCHEMA = _object(
    {
        "schwellen": _object(
            {
                "satz_woerter": MEASURE_PARAMS_SCHEMA["properties"][
                    "satz_woerter"
                ],
                "fremd_als_eigen_max": _COUNT,
                "ausbeute_min": MEASURE_PARAMS_SCHEMA["properties"][
                    "ausbeute_min"
                ],
            }
        ),
        "gesamt": _NUMBERS,
        "nachrichten": {
            "type": "object",
            "propertyNames": _ID,
            "additionalProperties": _NUMBERS,
        },
        "ergebnis": {"enum": list(RESULTS)},
    }
)

MARKING = Draft202012Validator(MARKING_SCHEMA)
TEMPLATE_PARAMS = Draft202012Validator(TEMPLATE_PARAMS_SCHEMA)
MEASURE_PARAMS = Draft202012Validator(MEASURE_PARAMS_SCHEMA)
GOLD = Draft202012Validator(GOLD_SCHEMA)
REPORT = Draft202012Validator(REPORT_SCHEMA)


def check_markers(marking: dict, where: str) -> None:
    """Die vier Markierzeichen sind verschieden, und keines enthält
    ein anderes; sonst wäre das Einlesen mehrdeutig."""
    for name in MARKERS:
        if any(
            other != name and marking[other] in marking[name]
            for other in MARKERS
        ):
            raise ContractError(
                f"{where}.{name}: überschneidet ein anderes Zeichen"
            )
