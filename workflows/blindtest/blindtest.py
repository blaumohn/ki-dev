"""Paket blindtest: prüft die Form einer Leserantwort."""

from jsonschema import Draft202012Validator

from ki_dev.flow_ops.reihe import PLUG as PLUG
from ki_dev.flow_ops.reihe import sample as sample
from ki_dev.flow_ops.reihe import take as take

_TEXT = {"type": "string"}

ANSWER_SCHEMA = {
    "type": "object",
    "required": ["antwort", "beleg"],
    "properties": {
        "antwort": {**_TEXT, "pattern": r"\S"},
        # Leer, wenn die Antwort nicht im Text steht.
        "beleg": _TEXT,
    },
}
_VALIDATOR = Draft202012Validator(ANSWER_SCHEMA)

_BELEG_HINT = "leer, wenn die Antwort nicht im Text steht"
_RULES = {
    ("answer", "invalid"): "braucht ein Objekt mit antwort und beleg",
    ("antwort", "missing"): "fehlt; braucht einen Text",
    ("antwort", "invalid"): "braucht einen Text",
    ("beleg", "missing"): f"fehlt; {_BELEG_HINT}",
    ("beleg", "invalid"): f"braucht einen Text; {_BELEG_HINT}",
}


def check_answer(ctx):
    """Die Antwort braucht Text in ``antwort`` und das Feld ``beleg``;
    ob sie stimmt, urteilt die Auswertung."""
    violations = sorted(set(_violations(ctx.inputs["answer"])))
    if not violations:
        return "passed"
    return {
        "event": "rejected",
        "meldung": " ".join(
            f"{field}: {_RULES[field, kind]}."
            for field, kind in violations
        ),
    }


def _violations(answer):
    """Verletzte Feldpfade als (Feld, Art), ohne Rohwerte."""
    for error in _VALIDATOR.iter_errors(answer):
        if error.validator == "required":
            yield from (
                (name, "missing") for name in error.validator_value
                if name not in error.instance
            )
        else:
            yield (error.path[0] if error.path else "answer", "invalid")
