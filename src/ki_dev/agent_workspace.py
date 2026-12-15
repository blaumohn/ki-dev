"""Aufbau von /workspace im Agent-Container aus den Mount-Dateien.

Jedes gewählte Repo liegt als /workspace/NAME, ein Repo je Mount-Datei;
das Repo der ersten Datei ist das Startverzeichnis. Repo ist ein
Bind-Ziel, das direktes Kind von /workspace ist. Geprüft werden die
normalisierten Dokumente aus agent_repo_contract.load_mount_file; der
Overlay-Teil ergänzt working_dir, ein .claude-tmpfs je Repo und, wenn
der Launcher-Checkout ein gewähltes Repo ist, seinen access-Ordner
schreibgeschützt. Wie agent_repo_contract importiert das Modul nur
diesen Helfer, damit ein Host-Python ohne Projekt-venv genügt.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from jsonschema import Draft202012Validator

from ki_dev.agent_repo_contract import FIELD, ContractError

WORKSPACE = PurePosixPath("/workspace")
ACCESS_DIR = "docker/agent-settings/access"
CLAUDE_TMPFS = ".claude:rw,nosuid,nodev,mode=1777"
_VOLUMES_VALIDATOR = Draft202012Validator(
    {
        "type": "array",
        "items": {
            "type": "object",
            "properties": {
                "type": {"type": "string"},
                "source": {"type": "string"},
                "target": {"type": "string", "pattern": r"^/"},
            },
            "required": ["type", "target"],
        },
    }
)
_VOLUMES_PATH = "services.agent.volumes"


@dataclass(frozen=True)
class WorkspaceRepo:
    label: str
    target: str
    source: str | None


def workspace_overlay(
    documents: list[tuple[Path, dict]], launcher_checkout: Path
) -> dict:
    """Overlay-Teil von services.agent aus (Dateiname, Dokument) in
    Aufrufreihenfolge."""
    repos = collect_repos(documents)
    launcher = launcher_checkout.resolve()
    access = [
        {
            "type": "bind",
            "source": str(launcher / ACCESS_DIR),
            "target": f"{repo.target}/{ACCESS_DIR}",
            "read_only": True,
            "bind": {"create_host_path": False},
        }
        for repo in repos
        if repo.source is not None
        and Path(repo.source).resolve() == launcher
    ]
    return {
        "working_dir": repos[0].target,
        "tmpfs": [f"{repo.target}/{CLAUDE_TMPFS}" for repo in repos],
        "volumes": access,
    }


def collect_repos(
    documents: list[tuple[Path, dict]],
) -> list[WorkspaceRepo]:
    """Repos aller Dateien; die erste Datei muss eines nennen."""
    repos: list[WorkspaceRepo] = []
    for position, (mount_file, document) in enumerate(documents):
        label = mount_file.name
        repo = file_repo(label, document)
        if repo is None:
            if position == 0:
                raise ContractError(
                    f"{label}: kein Bind-Ziel unter {WORKSPACE}/NAME; "
                    "die erste Mount-Datei bestimmt den Start"
                )
            continue
        for known in repos:
            if known.target == repo.target:
                raise ContractError(
                    f"{label}: {repo.target} belegt schon {known.label}"
                )
        repos.append(repo)
    return repos


def file_repo(label: str, document: dict) -> WorkspaceRepo | None:
    """Das eine Repo-Ziel einer Datei; x-ki-dev.repo liegt darunter."""
    volumes = agent_volumes(label, document)
    repo = None
    for index, volume in enumerate(volumes):
        if volume["type"] != "bind":
            continue
        target = PurePosixPath(volume["target"])
        path = f"{label}: {_VOLUMES_PATH}.{index}.target"
        if target == WORKSPACE:
            raise ContractError(
                f"{path}: {WORKSPACE} selbst ist kein Repo-Ziel; "
                f"erwartet {WORKSPACE}/NAME"
            )
        if target.parent != WORKSPACE:
            continue
        if repo is not None:
            raise ContractError(
                f"{path}: zweites Repo-Ziel neben {repo.target}; "
                "ein Repo je Mount-Datei"
            )
        repo = WorkspaceRepo(label, str(target), volume.get("source"))
    check_contract_repo(label, document)
    return repo


def agent_volumes(label: str, document: dict) -> list[dict]:
    services = document.get("services") or {}
    agent = services.get("agent") or {}
    volumes = agent.get("volumes", [])
    for error in _VOLUMES_VALIDATOR.iter_errors(volumes):
        parts = [_VOLUMES_PATH, *map(str, error.absolute_path)]
        raise ContractError(f"{label}: {'.'.join(parts)}: ungültig")
    return volumes


def check_contract_repo(label: str, document: dict) -> None:
    contract = document.get(FIELD)
    if not isinstance(contract, dict) or "repo" not in contract:
        return
    repo = PurePosixPath(str(contract["repo"]))
    if WORKSPACE not in repo.parents:
        raise ContractError(
            f"{label}: {FIELD}.repo: liegt nicht unter {WORKSPACE}"
        )
