"""Kontrollierte, wiederholbare Git-Finalisierung nach einem
Review-PASS."""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Protocol

from ki_dev.deltas import (
    ChangeMedium,
    RefBoundary,
    VcsRef,
    build_beads_delta,
    capture_beads_ref,
    checkpoint_step_result,
)
from ki_dev.ops.git.identity import check_identity, git_identity
from ki_dev.ops.git.rebase import rebase_reviewed
from ki_dev.ops.git.support import (
    BeadsDrift,
    FinalizationFailure,
    _git,
    _require_clean,
    _text,
)


class Finalizer(Protocol):
    def prepare_review(self, source: Path) -> dict[str, object]: ...

    def freeze(
        self,
        *,
        source: Path,
        run_id: str,
        base_refs: dict[str, object],
        reviewed_refs: dict[str, object],
        beads_read_set: list[str] | None = None,
    ) -> dict[str, object]: ...

    def finalize_history(
        self, frozen: dict[str, object]
    ) -> dict[str, object]: ...

    def verify(
        self,
        frozen: dict[str, object],
        final: dict[str, object],
    ) -> dict[str, object]: ...

    def integrate(
        self,
        frozen: dict[str, object],
        final: dict[str, object],
    ) -> dict[str, object]: ...

    def rebase(
        self,
        frozen: dict[str, object],
        run_base: dict[str, object],
    ) -> dict[str, object]: ...


@dataclass(frozen=True)
class RepositoryFinalizer:
    """Finalisiert einen isolierten Git-Arbeitszweig in einen
    Ziel-Worktree.

    Der kleine Schnitt unterstuetzt absichtlich nur dateibasierte
    Ergebnisse. Ein Git-Worktree isoliert die von Beads verwendete
    Dolt-Datenbank nicht; Änderungen an gelesenen Vorgängen benötigen
    deshalb eine Entscheidung des Menschen.
    """

    target_workdir: Path
    target_ref: str
    commit_message: str
    data_mode: str = "file_proposal"

    def prepare_review(self, source: Path) -> dict[str, object]:
        return asdict(checkpoint_step_result(
            source, message="ki-dev: Review-Arbeitsstand"
        ))

    def __post_init__(self) -> None:
        if self.data_mode != "file_proposal":
            raise ValueError(
                "nur data_mode='file_proposal' wird unterstuetzt; "
                "direkte Beads-/Dolt-Schreibauftraege brauchen einen "
                "isolierten, versionierten DB-Arbeitsstand"
            )
        if not self.target_ref.startswith("refs/heads/"):
            raise ValueError("target_ref muss mit refs/heads/ beginnen")
        if not self.commit_message.strip():
            raise ValueError("commit_message darf nicht leer sein")

    def freeze(
        self,
        *,
        source: Path,
        run_id: str,
        base_refs: dict[str, object],
        reviewed_refs: dict[str, object],
        beads_read_set: list[str] | None = None,
    ) -> dict[str, object]:
        base_git = _ref_value(base_refs, "git")
        reviewed_git = _ref_value(reviewed_refs, "git")
        base_beads = _ref_value(base_refs, "beads")
        reviewed_beads = _ref_value(reviewed_refs, "beads")
        current_beads = _capture_beads_value(source)
        ignored = _check_beads_drift(
            source, base_beads, reviewed_beads, current_beads,
            beads_read_set,
        )
        _require_clean(source, "gepruefter Arbeitsstand")
        _require_equal(
            _git(source, "rev-parse", "HEAD"),
            reviewed_git,
            "HEAD ist nicht mehr der vom Reviewer gepruefte Commit",
        )
        _git(
            source,
            "merge-base",
            "--is-ancestor",
            base_git,
            reviewed_git,
        )
        reviewed_tree = _git(
            source, "rev-parse", f"{reviewed_git}^{{tree}}"
        )
        _require_same_repository(source, self.target_workdir)
        author_name, author_email = git_identity(self.target_workdir)
        return {
            "run_id": run_id,
            "author_name": author_name,
            "author_email": author_email,
            "source_workdir": str(source.resolve()),
            "target_workdir": str(self.target_workdir.resolve()),
            "target_ref": self.target_ref,
            "base_commit": base_git,
            "reviewed_commit": reviewed_git,
            "reviewed_tree": reviewed_tree,
            "base_beads_commit": base_beads,
            "reviewed_beads_commit": current_beads,
            "ignored_beads": ignored,
            "data_mode": self.data_mode,
        }

    def finalize_history(
        self, frozen: dict[str, object]
    ) -> dict[str, object]:
        source = Path(_text(frozen, "source_workdir"))
        reviewed = _text(frozen, "reviewed_commit")
        check_identity(
            _text(frozen, "author_name"), _text(frozen, "author_email")
        )
        timestamp = _git(source, "show", "-s", "--format=%ct", reviewed)
        env = {
            **os.environ,
            "GIT_AUTHOR_NAME": _text(frozen, "author_name"),
            "GIT_AUTHOR_EMAIL": _text(frozen, "author_email"),
            "GIT_COMMITTER_NAME": _text(frozen, "author_name"),
            "GIT_COMMITTER_EMAIL": _text(frozen, "author_email"),
            "GIT_AUTHOR_DATE": f"{timestamp} +0000",
            "GIT_COMMITTER_DATE": f"{timestamp} +0000",
        }
        final_commit = _git(
            source,
            "commit-tree",
            _text(frozen, "reviewed_tree"),
            "-p",
            _text(frozen, "base_commit"),
            "-m",
            self.commit_message,
            "-m",
            f"Generated-by: ki-dev ({_text(frozen, 'run_id')})",
            env=env,
        )
        return {"final_commit": final_commit}

    def verify(
        self,
        frozen: dict[str, object],
        final: dict[str, object],
    ) -> dict[str, object]:
        try:
            source = Path(_text(frozen, "source_workdir"))
            target = Path(_text(frozen, "target_workdir"))
            final_commit = _text(final, "final_commit")
            _require_clean(source, "gepruefter Arbeitsstand")
            _require_clean(target, "Zielarbeitsstand")
            _require_equal(
                _git(source, "rev-parse", "HEAD"),
                _text(frozen, "reviewed_commit"),
                "gepruefter Arbeitszweig ist nach PASS gedriftet",
            )
            _require_equal(
                _capture_beads_value(source),
                _text(frozen, "reviewed_beads_commit"),
                "Beads-/Dolt-Stand ist nach PASS gedriftet",
            )
            _require_equal(
                _git(source, "rev-parse", f"{final_commit}^{{tree}}"),
                _text(frozen, "reviewed_tree"),
                "finaler Baum weicht vom geprueften Baum ab",
            )
            _require_target_ref(target, _text(frozen, "target_ref"))
            target_head = _git(target, "rev-parse", "HEAD")
            allowed = {
                _text(frozen, "base_commit"),
                final_commit,
            }
            if target_head not in allowed:
                return {
                    "ok": False, "target_drifted": True,
                    "detail": (
                        "Zielreferenz ist seit Laufbeginn gedriftet"
                    ),
                }
        except FinalizationFailure as exc:
            return {"ok": False, "detail": str(exc)}
        return {"ok": True, "detail": "Baum und Zielreferenz stimmen"}

    def integrate(
        self,
        frozen: dict[str, object],
        final: dict[str, object],
    ) -> dict[str, object]:
        verified = self.verify(frozen, final)
        if not verified["ok"]:
            return verified
        target = Path(_text(frozen, "target_workdir"))
        final_commit = _text(final, "final_commit")
        if _git(target, "rev-parse", "HEAD") != final_commit:
            try:
                _git(target, "merge", "--ff-only", final_commit)
            except FinalizationFailure as exc:
                return {"ok": False, "detail": str(exc)}
        try:
            _require_equal(
                _git(target, "rev-parse", "HEAD"),
                final_commit,
                "Fast-forward hat nicht den finalen Commit erreicht",
            )
            _require_equal(
                _git(target, "rev-parse", "HEAD^{tree}"),
                _text(frozen, "reviewed_tree"),
                "integrierter Baum weicht vom geprueften Baum ab",
            )
            _require_clean(target, "integrierter Zielarbeitsstand")
        except FinalizationFailure as exc:
            return {"ok": False, "detail": str(exc)}
        return {"ok": True, "detail": "Fast-forward integriert"}

    def rebase(
        self,
        frozen: dict[str, object],
        run_base: dict[str, object],
    ) -> dict[str, object]:
        return rebase_reviewed(frozen, run_base)


@dataclass
class StaticFinalizer:
    """Deterministischer Finalizer fuer Laufzeittests ohne
    Git-Wirkung."""

    fail_verify: bool = False
    fail_integrate: bool = False
    failure: str | None = None

    def prepare_review(self, source: Path) -> dict[str, object]:
        del source
        return {}

    def freeze(self, **kwargs: object) -> dict[str, object]:
        self._require_enabled()
        return {"run_id": kwargs["run_id"], "reviewed_tree": "tree-1"}

    def finalize_history(
        self, frozen: dict[str, object]
    ) -> dict[str, object]:
        self._require_enabled()
        del frozen
        return {"final_commit": "final-1"}

    def verify(
        self,
        frozen: dict[str, object],
        final: dict[str, object],
    ) -> dict[str, object]:
        self._require_enabled()
        del frozen, final
        return {"ok": not self.fail_verify, "detail": "fake verify"}

    def integrate(
        self,
        frozen: dict[str, object],
        final: dict[str, object],
    ) -> dict[str, object]:
        self._require_enabled()
        del frozen, final
        return {
            "ok": not self.fail_integrate,
            "detail": "fake integrate",
        }

    def rebase(
        self,
        frozen: dict[str, object],
        run_base: dict[str, object],
    ) -> dict[str, object]:
        self._require_enabled()
        del frozen
        return {
            "event": "rebased", "run_base": run_base,
            "detail": "fake rebase",
        }


    def _require_enabled(self) -> None:
        if self.failure:
            raise FinalizationFailure(self.failure)

def _check_beads_drift(
    source: Path, base: str, reviewed: str, current: str,
    scope: list[str] | None,
) -> list[str]:
    if base == reviewed == current:
        return []
    # Altläufe ohne gespeicherte Lesemenge behalten den konservativen
    # Halt. Ihre ursprüngliche Lesemenge lässt sich nicht nachweisen.
    affected = scope is None
    ignored = set()
    if scope is not None:
        for result in sorted({reviewed, current} - {base}):
            delta = build_beads_delta(source, RefBoundary(
                VcsRef(ChangeMedium.BEADS, base),
                VcsRef(ChangeMedium.BEADS, result),
            ))
            changed = {item.issue_id for item in delta.issues}
            affected |= bool(changed.intersection(scope))
            ignored.update(changed.difference(scope))
    if affected:
        raise BeadsDrift(
            "Beads-/Dolt-Stand weicht von der Laufbasis ab; "
            "Fortsetzen mit: resume RUN "
            f"--accept-beads {current}"
        )
    return sorted(ignored)


def _ref_value(refs: object, medium: str) -> str:
    if not isinstance(refs, dict):
        raise FinalizationFailure(f"{medium}-Referenz fehlt")
    item = refs.get(medium)
    if not isinstance(item, dict):
        raise FinalizationFailure(f"{medium}-Referenz fehlt")
    value = item.get("value")
    if not isinstance(value, str) or not value:
        raise FinalizationFailure(f"{medium}-Referenz ist ungueltig")
    return value


def _capture_beads_value(repo: Path) -> str:
    return capture_beads_ref(repo).value


def _require_target_ref(repo: Path, expected: str) -> None:
    actual = _git(repo, "symbolic-ref", "-q", "HEAD")
    _require_equal(
        actual, expected, "Ziel-Worktree steht auf fremder Referenz"
    )


def _require_same_repository(source: Path, target: Path) -> None:
    args = ("rev-parse", "--path-format=absolute", "--git-common-dir")
    source_common = _git(source, *args)
    target_common = _git(target, *args)
    _require_equal(
        str(Path(source_common).resolve()),
        str(Path(target_common).resolve()),
        "Quell- und Ziel-Worktree gehoeren nicht zum selben Repository",
    )


def _require_equal(actual: str, expected: str, message: str) -> None:
    if actual != expected:
        raise FinalizationFailure(f"{message}: {actual} != {expected}")


