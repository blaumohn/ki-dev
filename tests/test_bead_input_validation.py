import pytest

from ki_dev.ops.context.bead_input import (
    BeadInput,
    BeadInputInvalidError,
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

    assert str(exc_info.value) == "acceptance_criteria; design"
