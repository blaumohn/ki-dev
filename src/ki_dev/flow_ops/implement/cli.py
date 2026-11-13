from __future__ import annotations

import hashlib
import tomllib
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import cast

from ki_dev.adapter.contract import RunTask
from ki_dev.adapter.registry import executor_specs
from ki_dev.config_sources import ConfigSource
from ki_dev.flow_ops.implement.cli_adapters import (
    ExecutorWrap,
    _adapter,
    _container_process,
    _has_session,
    _turn_budget,
    _unwrapped,
    adapter_overrides,
    sessionless_executors,
)
from ki_dev.flow_ops.implement.cli_values import (
    _check,
    _limits,
    _list,
    _load_json,
    _mapping,
    _projection,
    _required_object,
    _safety,
    _text,
)
from ki_dev.flow_ops.implement.config import (
    ROLES,
    RunConfigError,
    check_run_config,
)
from ki_dev.flow_ops.implement.runtime import (
    RunResult,
    RunRuntime,
    read_run_status,
)
from ki_dev.ops.git.finalizer import (
    FinalizationFailure,
    RepositoryFinalizer,
)
from ki_dev.ops.git.identity import git_identity
from ki_dev.repository_evidence import RepositoryEvidenceCollector
from ki_dev.review_context import ProjectionLimits
from ki_dev.run_store import RunStore
from ki_dev.usage_accounting import metadata

"""Lauf-Konfiguration und Befehle des Ausführers für ``implement``.

Ein Profil (TOML) beschreibt Grenzen, Prüfungen, Finalisierung und je
Rolle den Adapter: ``claude`` oder ``codex`` (Agentensitzung, ohne
``session_id`` neu angelegt), ``manual`` (Mensch als Bote) oder ``mock``
(vorgegebene Antworten, ohne Anbieterzugang). Den Auftrag (``task``,
``acceptance_criteria``, ``sources``) setzt der Aufrufer aus dem Bead
ein; das Profil darf ihn nicht enthalten.
"""


# Profile liegen je Projekt unter .ki-dev/profiles/NAME.toml; ohne
# --profile gilt NAME = default.
PROFILE_DIR = Path(".ki-dev/profiles")
DEFAULT_PROFILE = "default"
CONFIG_SOURCE = ConfigSource(
    "-f implement",
    "--profile NAME → .ki-dev/profiles/NAME.toml",
    path=PROFILE_DIR / f"{DEFAULT_PROFILE}.toml",
)
# Felder des Auftrags: kommen vom Aufrufer (Bead), nie aus dem Profil.
TASK_FIELDS = frozenset({"task", "acceptance_criteria", "sources"})


# Hülle um den Executor einer Rolle (z. B. Live-Ansicht); der Aufrufer
# steckt sie ein, der Ausführer kennt keine Anzeige.
# Liest die Felder des Auftrags (``TASK_FIELDS``) für die gespeicherte
# Konfiguration neu; der Aufrufer kennt die Quelle (Bead).
TaskRefresh = Callable[[dict[str, object]], dict[str, object]]


def profile_path(name: str, cwd: Path) -> Path:
    """``NAME`` → ``.ki-dev/profiles/NAME.toml``; ein Wert mit ``/``
    oder Endung ``.toml`` ist der Pfad selbst."""
    if "/" in name or name.endswith(".toml"):
        return cwd / name
    return cwd / PROFILE_DIR / f"{name}.toml"


@dataclass(frozen=True)
class Profile:
    """Geprüftes Profil samt Nachweis, mit welcher Datei ein Lauf
    startete (Pfad und SHA-256 im Manifest)."""

    path: Path
    sha256: str
    values: dict[str, object]

    def ref(self) -> dict[str, str]:
        return {"path": str(self.path), "sha256": self.sha256}


def load_profile(path: Path) -> Profile:
    """Profil lesen und prüfen; Auftragsfelder darin sind ein Fehler."""
    try:
        data = path.read_bytes()
        profile = tomllib.loads(data.decode("utf-8"))
    except OSError as exc:
        raise RunConfigError(
            f"Profil {path} nicht lesbar: "
            f"{exc.strerror or type(exc).__name__}"
        ) from exc
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise RunConfigError(
            f"Profil {path}: kein gültiges TOML ({exc})"
        ) from exc
    task_fields = sorted(TASK_FIELDS & set(profile))
    if task_fields:
        raise RunConfigError(
            f"Profil {path}: Auftragsfelder {task_fields} kommen aus "
            "dem Bead, nicht aus dem Profil"
        )
    check_run_config(profile, f"Profil {path}")
    return Profile(path, hashlib.sha256(data).hexdigest(), profile)


def start_run(
    config: dict[str, object],
    *,
    run_id: str | None,
    runs_dir: Path,
    wrap: ExecutorWrap = _unwrapped,
    profile: Profile | None = None,
) -> RunResult:
    """Neuen Lauf aus Profil und Auftrag (ein Objekt) starten;
    ``profile`` belegt im Manifest, aus welcher Datei es kam."""
    check_run_config(config, "Laufkonfiguration")
    config = dict(config)
    # Effektive Defaults bleiben ueber Upgrades nachvollziehbar.
    for role in ROLES:
        values = _required_object(config, role)
        spec = executor_specs().get(cast(str, values.get("executor")))
        if spec is not None and not _has_session(spec):
            continue
        config[role] = {
            **values,
            "budget": asdict(_turn_budget(values.get("budget", {}))),
        }
    actual_run_id = run_id or f"run-{uuid.uuid4().hex[:12]}"
    task = _task(config, actual_run_id)
    usage_task = _usage_task(config)
    limits = _limits(config.get("limits", {}))
    projection = _projection(config.get("projection_limits", {}))
    _require_target_identity(config)
    with _runtime(
        config, RunStore(runs_dir, actual_run_id), projection, wrap
    ) as runtime:
        return runtime.start(
            task,
            limits,
            manifest_extra={
                "configuration": config,
                **({"profile": profile.ref()} if profile else {}),
                # Nur bei explizit konfigurierter Aufgabenbindung; sonst
                # bleibt die Zurechnung sichtbar unvollstaendig
                # (attribution_missing) statt geraten zu werden.
                **(
                    {"usage_task": usage_task}
                    if usage_task is not None
                    else {}
                ),
            },
        )


def resume_run(
    run_id: str,
    *,
    runs_dir: Path,
    answer: str | None,
    accept_beads: str | None = None,
    reconcile_result: Path | None = None,
    wrap: ExecutorWrap = _unwrapped,
    overrides: dict[str, dict[str, object]] | None = None,
    refresh: TaskRefresh | None = None,
) -> RunResult:
    """Lauf fortsetzen; ``overrides`` ersetzt Rollen nur für diesen
    Aufruf, das write-once-Manifest bleibt unverändert. ``refresh``
    liest die Felder des Auftrags neu (Bead): ein geänderter Auftrag
    ist eine Entscheidung des Menschen."""
    store = RunStore(runs_dir, run_id)
    manifest = store.load_manifest()
    config = {
        **_required_object(manifest, "configuration"),
        **(overrides or {}),
    }
    check_run_config(config, f"Lauf {run_id}")
    projection = _projection(config.get("projection_limits", {}))
    with _runtime(config, store, projection, wrap) as runtime:
        if reconcile_result is not None:
            if answer is not None:
                raise RunConfigError(
                    "--answer und --reconcile-result sind exklusiv"
                )
            artifact = _load_json(reconcile_result)
            current = runtime.result()
            if current.operation_id is None:
                raise RunConfigError(
                    "Lauf hat keine abzugleichende Operation"
                )
            return runtime.reconcile(
                current.operation_id, artifact, accept_beads
            )
        task = None
        if refresh is not None:
            task = _task({**config, **refresh(config)}, run_id)
        return runtime.resume(answer, task, accept_beads)


def status_run(run_id: str, *, runs_dir: Path) -> RunResult:
    """Lies den Status eines Laufs, ohne ihn fortzusetzen oder zu
    veraendern."""
    store = RunStore(runs_dir, run_id)
    manifest = store.load_manifest()
    _required_object(manifest, "configuration")
    return read_run_status(store)


def status_document(
    run_id: str, *, runs_dir: Path
) -> dict[str, object]:
    """Status wie :func:`status_run` plus Profilnachweis des Manifests
    (``None`` bei einem Lauf ohne Profil)."""
    result = status_run(run_id, runs_dir=runs_dir)
    manifest = RunStore(runs_dir, run_id).load_manifest()
    profile = manifest.get("profile")
    return {**result_document(result), "profile": profile}


def result_document(result: RunResult) -> dict[str, object]:
    """Laufergebnis als JSON; ``observations`` nur, wenn das letzte
    Review welche nennt: Sie warten auf den Menschen."""
    document: dict[str, object] = {
        "run_id": result.run_id,
        "status": result.status,
        "phase": result.phase.value,
        "round_id": result.round_id,
        "detail": result.detail,
        "operation_id": result.operation_id,
    }
    if result.observations:
        document["observations"] = list(result.observations)
    return document


def _runtime(
    config: dict[str, object],
    store: RunStore,
    projection: ProjectionLimits,
    wrap: ExecutorWrap,
) -> RunRuntime:
    build = _required_object(config, "worker")
    review = _required_object(config, "review")
    if (
        "session_id" in build
        and build.get("session_id") == review.get("session_id")
    ):
        raise RunConfigError(
            "Bau und Review brauchen unabhaengige Sitzungen"
        )
    checks = tuple(_check(item) for item in _list(config, "tests"))
    limits = _limits(config.get("limits", {}))
    finalizer = _finalizer(_required_object(config, "finalization"))
    process = _container_process(config)
    return RunRuntime(
        store=store,
        worker=_adapter(build, "worker", store, wrap, process),
        reviewer=_adapter(review, "review", store, wrap, process),
        evidence_collector=RepositoryEvidenceCollector(
            checks=checks,
            round_limit=limits.changes_rounds + 1,
            process=process,
        ),
        finalizer=finalizer,
        limits=projection,
        safety_limits=_safety(config.get("safety_limits", {})),
    )


def _task(config: dict[str, object], run_id: str) -> RunTask:
    """Auftrag aus der geprüften Konfiguration; Typen sichert
    :func:`check_run_config`, hier nur die Pflicht des Auftrags."""
    if "acceptance_criteria" not in config:
        raise RunConfigError("acceptance_criteria fehlt")
    sources = cast(list[str], config.get("sources", []))
    criteria = cast(list[str], config["acceptance_criteria"])
    env = cast(dict[str, str], config.get("env", {}))
    workdir = Path(_text(config, "workdir")).resolve()
    try:
        return RunTask(
            run_id=run_id,
            task=_text(config, "task"),
            sources=tuple(sources),
            workdir=workdir,
            access_profile=_text(config, "access_profile"),
            acceptance_criteria=tuple(criteria),
            env=dict(env),
        )
    except (TypeError, ValueError) as exc:
        raise RunConfigError(str(exc)) from exc


def _usage_task(config: dict[str, object]) -> dict[str, str] | None:
    """Explizite Aufgabenbindung fuer die Verbrauchszurechnung.

    ``None`` heisst: keine Bindung konfiguriert (die Zurechnung bleibt
    dann sichtbar unvollstaendig). Ist ``usage_task`` gesetzt, verlangt
    der Vertrag (v1-safety-contract.de.md, A) bead_id, task_revision,
    family_id und family_revision; parent_bead_id ist optional. Die
    Werte landen unveraendert im write-once-Manifest (Leser:
    ``RunRuntime._usage_attribution``); Resume liest sie von dort und
    behaelt damit Revisionen und Laufbilanz. Entscheidung B (Vertrag
    A/C): ein geaenderter Auftrag ist ein ausdruecklich freigegebener
    neuer Lauf mit eigener run_id, eigenem Budget und frischen
    Sitzungen; ``family_id`` verbindet die Laeufe im kumulativen
    Familienbericht. Es gibt weder einen Revisionswechsel ueber
    ``resume_run`` noch eine Revisionshistorie im Manifest.
    """
    if "usage_task" not in config:
        return None
    binding = _mapping(config["usage_task"], "usage_task")
    result: dict[str, str] = {}
    for key, item in binding.items():
        # Dieselbe Regel wie UsageAttribution, damit ein Wert nicht erst
        # bei der Aufrufreservierung mit ValueError scheitert.
        try:
            result[key] = cast(str, metadata(item))
        except ValueError as exc:
            raise RunConfigError(f"usage_task.{key}: {exc}") from exc
        if item is None:
            raise RunConfigError(
                f"usage_task.{key} darf nicht null sein"
            )
    return result


def _finalizer(value: dict[str, object]) -> RepositoryFinalizer:
    # ``data_mode`` darf fehlen: der Finalisierer kennt seinen einzigen
    # unterstützten Wert selbst.
    mode = (
        {"data_mode": _text(value, "data_mode")}
        if "data_mode" in value
        else {}
    )
    try:
        return RepositoryFinalizer(
            target_workdir=Path(
                _text(value, "target_workdir")
            ).resolve(),
            target_ref=_text(value, "target_ref"),
            commit_message=_text(value, "commit_message"),
            **mode,
        )
    except ValueError as exc:
        raise RunConfigError(str(exc)) from exc


def _require_target_identity(config: dict[str, object]) -> None:
    """Fehlt die Identität, meldet das der Start, nicht erst der
    Abschluss nach bezahlten Agentenaufrufen."""
    finalization = _required_object(config, "finalization")
    target = Path(_text(finalization, "target_workdir")).resolve()
    try:
        git_identity(target)
    except FinalizationFailure as exc:
        raise RunConfigError(
            f"finalization.target_workdir: {exc}"
        ) from exc


__all__ = [
    "adapter_overrides", "sessionless_executors",
]
