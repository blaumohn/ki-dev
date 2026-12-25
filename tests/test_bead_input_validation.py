import json
import shlex

import pytest

from ki_dev.ops.context.bead_input import (
    BeadInput,
    BeadInputInvalidError,
    criteria_with_refs,
    validate_bead_input,
)
from tests.turn_helpers import render_handoff


def test_materialize_review_rejects_misfiled_contract_fields():
    issue = BeadInput(
        id="x-1",
        title="Auftrag",
        description=(
            "Ziel: Leere Eingaben melden.\n\n"
            "## Entwurf\nDie Übergabe validiert die Eingabe.\n\n"
            "## Abnahmekriterien\n"
            "1. [error] Leere Eingaben werden abgelehnt."
        ),
        design=None,
        acceptance_criteria=None,
        source_refs=["docs/design/a.md#L12-L40"],
        model_tier="mittel",
    )

    with pytest.raises(BeadInputInvalidError) as exc_info:
        render_handoff(issue, "materialize.review", relay=True)

    assert exc_info.value.problems == ("acceptance_criteria", "design")
    assert str(exc_info.value) == (
        "Vorgang x-1: "
        "acceptance_criteria fehlt oder ist leer. "
        "Abhilfe: bd update x-1 --acceptance=TEXT; "
        "design fehlt oder ist leer. "
        "Abhilfe: bd update x-1 --design=TEXT"
    )


REFS = "metadata.handoff.source_refs"
TIER = "metadata.handoff.model_tier"


def _metadata_examples(error):
    """Die JSON-Argumente der genannten bd-Befehle."""
    words = shlex.split(str(error))
    return [
        json.loads(words[index + 1])
        for index, word in enumerate(words) if word == "--metadata"
    ]


@pytest.mark.parametrize(
    ("field", "option"),
    [
        ("title", "--title"),
        ("description", "--description"),
        ("design", "--design"),
        ("acceptance_criteria", "--acceptance"),
    ],
)
def test_each_bead_field_names_its_option(field, option):
    error = BeadInputInvalidError((field,), "x-1")
    assert error.problems == (field,)
    assert str(error) == (
        f"Vorgang x-1: {field} fehlt oder ist leer. "
        f"Abhilfe: bd update x-1 {option}=TEXT"
    )


@pytest.mark.parametrize("problem", [REFS, f"{REFS}[2]"])
def test_source_refs_example_is_valid_json_and_input(problem):
    error = BeadInputInvalidError((problem,), "x-1")
    assert f"{problem} fehlt oder ist ungültig" in str(error)
    assert "bd update x-1 --metadata '" in str(error)
    (example,) = _metadata_examples(error)
    issue = BeadInput(
        id="x-1", title="T", description="D", **example["handoff"]
    )
    assert validate_bead_input(issue, ("source_refs",)) == ()


def test_model_tier_example_comes_from_the_flow():
    error = BeadInputInvalidError((REFS, TIER), "x-1", ("xs", "xl"))
    refs, tier = _metadata_examples(error)
    assert list(refs["handoff"]) == ["source_refs"]
    assert tier == {"handoff": {"model_tier": "xs"}}


def test_other_findings_keep_their_text_after_the_id():
    findings = (
        "acceptance_criteria: nicht nummeriert",
        "Kriterium 1: `sh -n a.sh` ohne [[tests]]-Eintrag",
        "Bead x-0: metadata.handoff.guidelines[a.yaml]: unbekannt",
    )
    error = BeadInputInvalidError(findings, "x-1")
    assert error.problems == findings
    assert str(error) == "Vorgang x-1: " + "; ".join(findings)


def test_gap_in_criteria_numbers_names_the_bead():
    issue = BeadInput(id="x-1", acceptance_criteria="1. A\n3. B")
    with pytest.raises(
        BeadInputInvalidError,
        match="^Vorgang x-1: acceptance_criteria: Nummerierung",
    ):
        criteria_with_refs(issue)


@pytest.mark.parametrize("bead_id", [None, "", " ", 7])
def test_unusable_id_leaves_the_findings_alone(bead_id):
    error = BeadInputInvalidError(("id", "description"), bead_id)
    assert str(error) == "id; description"


def test_message_contains_no_field_values():
    issue = BeadInput(
        id="x-1", title="GEHEIM-T", description="GEHEIM-D",
        design="GEHEIM-E", acceptance_criteria=["GEHEIM-A"],
        source_refs=["GEHEIM-Q", 7], model_tier="GEHEIM-M",
    )
    with pytest.raises(BeadInputInvalidError) as caught:
        render_handoff(issue, "materialize.review", relay=True)
    assert set(caught.value.problems) == {
        "acceptance_criteria", f"{REFS}[1]", TIER,
    }
    assert "GEHEIM" not in str(caught.value)
