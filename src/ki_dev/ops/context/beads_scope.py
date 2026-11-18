"""Die beim Start gelesenen Vorgänge für die Driftprüfung festhalten."""

import re

from ki_dev.ops.context.bead_input import (
    BeadInput,
    BeadInputInvalidError,
    validate_bead_input,
)


def read_set(issue: BeadInput) -> list[str]:
    """Eltern ohne Epic-Hinweis gehören ebenfalls zur Lesemenge."""
    require = (
        {"source_refs"} if issue.source_refs is not None else set()
    )
    if problems := validate_bead_input(issue, require=require):
        raise BeadInputInvalidError(problems)
    ids = {issue.id, *issue.parent_ids}
    prefix = issue.id.rpartition("-")[0]
    for ref in issue.source_refs or ():
        if match := re.fullmatch(r"bd:([^#\s]+)(?:#[^\s]+)?", ref):
            bead_id = match[1]
            canonical = (
                bead_id if "-" in bead_id else f"{prefix}-{bead_id}"
            )
            ids.add(canonical)
    return sorted(ids)
