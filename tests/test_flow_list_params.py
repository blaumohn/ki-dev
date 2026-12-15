"""Op-Parameter als Listen von Zeichenketten: Laden des Ablaufs,
Profilwerte und Übergabe an die Op (ki-dev-ablauf-urq.19.1)."""

import pytest

from ki_dev.flow.model import FlowError, load_flow_file
from ki_dev.handoff.package_functions import PackageFunction
from ki_dev.runner.profile_params import ProfileError, validate_params
from tests.test_flow_package_own_ops import FLOW, TEMPLATE
from tests.test_runner_profile import BASE, profile

START = 'params = { sources = ["a/*.md", "b/**"], cap = 3 }'


def flow_text(params):
    return FLOW.replace(
        'do = "count.advance"', f'do = "advance"\n{params}',
    ).replace('do = "count.prepare"', 'do = "prepare"')


def load(tmp_path, params=START):
    templates = tmp_path / "templates" / "zaehlen"
    templates.mkdir(parents=True)
    (templates / "read.txt").write_text(TEMPLATE, encoding="utf-8")
    path = tmp_path / "zaehlen.toml"
    path.write_text(flow_text(params), encoding="utf-8")
    return load_flow_file(path)


def test_flow_with_string_list_loads_and_op_receives_list(tmp_path):
    flow = load(tmp_path)
    binding = flow.bindings["advance"]
    assert binding.params == {"sources": ["a/*.md", "b/**"], "cap": 3}
    seen = []
    function = PackageFunction(
        lambda ctx: seen.append(ctx.params) or "done", binding,
    )
    function.spec(tmp_path, {}).execute([], [])
    assert seen == [{"sources": ["a/*.md", "b/**"], "cap": 3}]
    assert isinstance(seen[0]["sources"], list)


def test_profile_list_overrides_list_start_value(tmp_path):
    flow = load(tmp_path)
    text = BASE + '[params.advance]\nsources = ["c/*.md"]\n'
    loaded = profile(tmp_path, text)
    validate_params(loaded.params, flow.bindings)
    seen = []
    function = PackageFunction(
        lambda ctx: seen.append(ctx.params) or "done",
        flow.bindings["advance"],
    )
    function.spec(tmp_path, loaded.params["advance"]).execute([], [])
    assert seen[0]["sources"] == ["c/*.md"]
    assert seen[0]["cap"] == 3


@pytest.mark.parametrize("value", [["a", 1], "a/*.md", 7, [["a"]]])
def test_profile_value_of_other_type_names_field_path(tmp_path, value):
    flow = load(tmp_path)
    with pytest.raises(ProfileError) as raised:
        validate_params({"advance": {"sources": value}}, flow.bindings)
    assert str(raised.value) == "params.advance.sources: anderer Typ"


def test_list_value_for_scalar_start_value_is_rejected(tmp_path):
    flow = load(tmp_path)
    with pytest.raises(ProfileError, match=r"params\.advance\.cap:"):
        validate_params({"advance": {"cap": ["3"]}}, flow.bindings)


def test_profile_schema_rejects_list_with_number(tmp_path):
    text = BASE + '[params.advance]\nsources = ["a", 1]\n'
    with pytest.raises(ProfileError, match=r"params\.advance\.sources"):
        profile(tmp_path, text)


def test_list_with_number_in_flow_fails_with_field_path(tmp_path):
    with pytest.raises(FlowError) as raised:
        load(tmp_path, 'params = { sources = ["a", 1] }')
    message = str(raised.value)
    assert "op.advance.params.sources" in message
    assert "1" not in message.split("op.advance")[1]
