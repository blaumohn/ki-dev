"""Muster in Antwortschemata, die nur Python kennt (ki-dev-ablauf-ti18).

Die Agenten-CLI übersetzt Muster nach ECMA-262 mit u-Flag. Beide
Tabellen sind mit node 22 gemessen; Python nimmt alle Muster an.
"""

import json
import re
from pathlib import Path

import pytest

from ki_dev.flow.model import FlowError, load_flow, load_flow_file
from ki_dev.flow.schema_patterns import check_patterns, schema_patterns
from ki_dev.handoff.package import load_package_ops
from tests.halt_question_package import FLOW_TEXT, ask_package
from tests.test_flow_package_external import (  # noqa: F401
    external_package,
    init_workdir,
    invoke,
)

FLOW_DIR = Path(__file__).resolve().parents[1] / "src/ki_dev/flow"

VALID = [
    r"\S", r"^[a-z]{2}$", r"(?!x)y", r"(?<=x)y", r"[\w-]+", r"[\-a]",
    r"[\b]", r"\/", r"\0", r"(a)\1", r"\xe4", r"\u00e4", r"a{2,}",
    r"[^\s]", r"[[]", r"[a&&b]", r"ä+",
    # Klasseninhalt und Escapes sind keine Syntax.
    r"[(?P*+{}]", r"\(\?P\{\]", r"\\Z", r"(?:(?=x))*", r"a+?",
]
# Muster und das Konstrukt, das die Meldung nennt.
PYTHON_ONLY = [
    (r"^[a-z]{2}\Z", r"\Z"), (r"\A", r"\A"), (r"\_", r"\_"),
    (r"\-", r"\-"), (r"\a", r"\a"), (r"\"", r"\""), (r"\#", r"\#"),
    (r"\@", r"\@"), (r"\01", r"\01"), (r"\N{BULLET}", r"\N"),
    (r"(?P<n>x)", "(?P<"), (r"(?i)x", "(?i"), (r"(?i:x)", "(?i"),
    (r"(?#c)x", "(?#"), (r"(?>x)", "(?>"), (r"(a)?(?(1)b|c)", "(?("),
    (r"x*+", "*+"), (r"x++", "++"), (r"a{", "{"), (r"a}", "}"),
    (r"a]", "]"), (r"a{,3}", "{,3}"), (r"(?=x)*", "* nach"),
    (r"[]a]", "[]"), (r"[^]a]", "[^]"),
    (r"x?+", "?+"), (r"x{2}+", "{2}+"),
    (r"(?<!(a))x|(?=(a))?", "? nach"),
    (r"[\a]", r"\a"), (r"[\1]", r"\1"),
]

CONFIRM = '''\
id = "confirm"
kind = "work"
operation = [{ do = "turn", template = "ask"'''
SCHEMA = (
    "\nanswer_schema = { properties = "
    "{ wert = { type = 'string', pattern = '^[a-z]{2}\\Z' } } }"
)
ROLE = '[roles.worker]\nbeads = "none"\nworktree = "read"\n\n'


def pattern_flow(*, role):
    """Ablauf, dessen zweite Übergabe das Muster verlangt: von einer
    Rolle oder vom Menschen."""
    operation = CONFIRM + (', role = "worker"' if role else "")
    flow = FLOW_TEXT.replace(
        CONFIRM + " }]", operation + " }]" + SCHEMA
    )
    assert SCHEMA in flow
    return flow.replace("[vocabulary]", ROLE + "[vocabulary]")


@pytest.mark.parametrize("pattern", VALID)
def test_shared_patterns_are_accepted(pattern):
    re.compile(pattern)
    check_patterns({
        "pattern": pattern, "patternProperties": {pattern: {}},
    }, "ablauf")


@pytest.mark.parametrize(("pattern", "construct"), PYTHON_ONLY)
@pytest.mark.parametrize(("schema", "path"), [
    (lambda p: {"pattern": p}, "pattern"),
    (
        lambda p: {"patternProperties": {p: {}}},
        "patternProperties.{pattern}",
    ),
    (
        lambda p: {"properties": {"a": {"items": {"pattern": p}}}},
        "properties.a.items.pattern",
    ),
], ids=["pattern", "patternProperties", "subschema"])
def test_python_only_patterns_are_rejected(
    pattern, construct, schema, path,
):
    re.compile(pattern)
    with pytest.raises(FlowError) as raised:
        check_patterns(schema(pattern), "ablauf")
    expected = path.replace("{pattern}", pattern)
    assert str(raised.value).startswith(
        f"ablauf: {expected}: {construct} "
    )


def test_pattern_unknown_to_python_is_rejected():
    with pytest.raises(FlowError, match="pattern: kein gültiger"):
        check_patterns({"pattern": r"\p{L}"}, "ablauf")


def test_patterns_are_found_in_every_subschema():
    leaf = {"pattern": "x"}
    schema = {
        "$defs": {"d": leaf}, "anyOf": [True, leaf], "not": leaf,
        "additionalProperties": False, "prefixItems": [leaf],
        "patternProperties": {"k": leaf},
        "dependentSchemas": {"s": {"then": leaf}},
    }
    assert {".".join(path) for path, _ in schema_patterns(schema)} == {
        "$defs.d.pattern", "anyOf.1.pattern", "not.pattern",
        "prefixItems.0.pattern", "patternProperties.k",
        "patternProperties.k.pattern",
        "dependentSchemas.s.then.pattern",
    }


def test_property_names_and_values_are_no_patterns():
    value = {"pattern": r"\Z"}
    schema = {
        "properties": {
            "pattern": {"type": "string"},
            "patternProperties": {"const": value},
        },
        "required": ["pattern"], "enum": [value], "default": value,
        "examples": [value],
    }
    assert list(schema_patterns(schema)) == []


def test_role_answer_with_python_pattern_fails_on_load(
    external_package,  # noqa: F811
):
    path = ask_package(external_package, flow=pattern_flow(role=True))
    with pytest.raises(FlowError) as raised:
        load_package_ops(load_flow_file(path))
    assert str(raised.value) == (
        "ask.toml: confirm: Antwortschema: properties.wert.pattern: "
        r"\Z ist in ECMA-262 (u-Flag) nicht zulässig"
    )


def test_human_answer_may_use_python_pattern(
    external_package,  # noqa: F811
):
    path = ask_package(external_package, flow=pattern_flow(role=False))
    schemas = load_package_ops(load_flow_file(path)).output_schemas
    assert schemas["confirm"]["properties"]["wert"]["pattern"].endswith(
        r"\Z"
    )


def test_start_rejects_pattern_before_any_agent_call(
    external_package, tmp_path, capsys,  # noqa: F811
):
    ask_package(external_package, flow=pattern_flow(role=True))
    work = json.dumps(str(init_workdir(tmp_path)))
    profile = tmp_path / "profile.toml"
    profile.write_text(
        f'workdir = {work}\naccess_profile = "read"\n'
        '[worker]\nexecutor = "mock"\nanswers = []\n'
        f'[finalization]\ntarget_workdir = {work}\n'
        'target_ref = "refs/heads/main"\ncommit_message = "Ergebnis"\n',
        "utf-8",
    )
    runs = tmp_path / "runs"
    _, err = invoke(
        capsys, "-f", "ask", "start", "x-1", "--profile", str(profile),
        "--run-id", "q", "--runs-dir", str(runs), code=2,
    )
    assert "confirm: Antwortschema: properties.wert.pattern" in (
        " ".join(err.split())
    )
    assert not runs.exists()


@pytest.mark.parametrize("path", sorted(FLOW_DIR.glob("*.toml")))
def test_shipped_flows_load(path):
    load_package_ops(load_flow(path.stem))
