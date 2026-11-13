"""Laufbasis vor dem Schreiben; manual trägt sie über Aufrufe weiter.

Die Position und die Antworten bleiben Eingaben von step. Nur die
Referenzgrenze wird als Artefakt außerhalb des Repositories abgelegt.
Eine neue erste Schreibübergabe ersetzt die vorherige Grenze.
"""

import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from ki_dev.ops.checks.empty import resolve_run_base
from ki_dev.ops.checks.preflight import PreflightConfigError
from ki_dev.run_paths import default_runs_dir
from ki_dev.step.package import Call


def initial_run_base(call: Call, start: str) -> object:
    """Default einer deklarierten Vorlauf-Eingabe beim Laufstart."""
    root = Path.cwd().resolve()
    if call.position is None:
        return resolve_run_base(root, None)
    key = hashlib.sha256(
        f"{root}\0{call.issue.id}".encode()
    ).hexdigest()
    path = default_runs_dir(root) / "manual-baselines" / f"{key}.json"
    new_write = call.position == start and not call.answered
    if not new_write and path.exists():
        try:
            base = json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, UnicodeError) as exc:
            raise PreflightConfigError(
                f"Laufbasis nicht lesbar: {path}"
            ) from exc
        return _stored_base(base, path)
    base = resolve_run_base(root, None)
    if base is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent,
            delete=False,
        ) as temporary:
            try:
                json.dump(base, temporary)
                temporary.close()
                os.replace(temporary.name, path)
            finally:
                Path(temporary.name).unlink(missing_ok=True)
    return base


def _stored_base(base: object, path: Path) -> object:
    """Eine gespeicherte Grenze darf nie als fehlende Basis gelten."""
    if isinstance(base, str) and base.strip():
        return base
    if isinstance(base, dict) and all(
        _valid_ref(base.get(medium), medium)
        for medium in ("git", "beads")
    ):
        return base
    raise PreflightConfigError(
        f"Ungültige gespeicherte Laufbasis: {path}"
    )


def _valid_ref(value: object, medium: str) -> bool:
    if isinstance(value, dict):
        if value.get("medium", medium) != medium:
            return False
        value = value.get("value")
    return isinstance(value, str) and bool(value.strip())
