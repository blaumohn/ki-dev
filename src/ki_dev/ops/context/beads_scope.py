"""Die beim Start gelesenen Vorgänge für die Driftprüfung festhalten."""

import re

from ki_dev.ops.context.bead_input import (
    BeadInput,
    BeadInputInvalidError,
    validate_bead_input,
)

_BEAD_REF = re.compile(r"bd:([^#\s]+)(?:#[^\s]+)?")


def read_set(issue: BeadInput) -> list[str]:
    """Der Vorgang, alle Eltern der Kette und die ``bd:``-Quellen."""
    require = (
        {"source_refs"} if issue.source_refs is not None else set()
    )
    if problems := validate_bead_input(issue, require=require):
        raise BeadInputInvalidError(problems, issue.id)
    ids = {issue.id, *issue.parent_ids}
    for ref in issue.source_refs or ():
        if bead_id := bead_ref_id(ref, issue.id):
            ids.add(bead_id)
    return sorted(ids)


def bead_ref_id(ref: str, own_id: str) -> str | None:
    """Volle Bead-ID eines ``bd:``-Verweises, sonst ``None``. Eine
    Kurzform erhält das Projektpräfix von ``own_id``."""
    match = _BEAD_REF.fullmatch(ref)
    if match is None:
        return None
    bead_id = match[1]
    if "-" in bead_id:
        return bead_id
    return f"{project_prefix(own_id)}-{bead_id}"


def project_prefix(bead_id: str) -> str:
    """Der Teil vor dem letzten ``-``: das Projekt der Bead-ID."""
    return bead_id.rpartition("-")[0]
