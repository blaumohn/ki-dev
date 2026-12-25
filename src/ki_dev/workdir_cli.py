"""Arbeitsordner für Paketabläufe mit einem eigenen Vorgangsspeicher."""

from __future__ import annotations

import json
from contextlib import ExitStack
from pathlib import Path
from shutil import copyfile, rmtree
from tempfile import TemporaryDirectory
from typing import Annotated, cast

import typer
from jsonschema import Draft202012Validator
from plumbum import CommandNotFound, local
from plumbum.commands.processes import ProcessTimedOut, run_proc

from ki_dev import workdir_profile
from ki_dev.adapter.executors.contract import Access
from ki_dev.beads_journal.git import GitError, run_git
from ki_dev.handoff_limit import CONFIG_KEY, CONFIG_TABLE
from ki_dev.handoff_limit_config import CONFIG_FILE
from ki_dev.ops.context.bead_limits import (
    LIMIT_PREFIX,
    LIMITED_FIELDS,
    REJECT_SWITCH,
    REJECT_VALUE,
)
from ki_dev.ops.context.beads_reader import BD_PROGRAM
from ki_dev.ops.context.guideline_config import (
    CONFIG_FILE as GUIDELINE_FILE,
)
from ki_dev.ops.context.guideline_config import (
    EXAMPLE as NO_GUIDELINES,
)

app = typer.Typer(help="Arbeitsordner für Paketabläufe verwalten.")

_GIT_CONFIG = {
    "core.hooksPath": "/dev/null",
    "core.fsmonitor": "false",
    "commit.gpgSign": "false",
}
_AGENT_FILES = ("AGENTS.md", "CLAUDE.md")
_AGENT_DIRS = (".agents", ".claude", ".codex", ".cursor")
_BD_TIMEOUT = 60
_FIELD_MAX_CHARS = 4000
_CREATED_BEAD = Draft202012Validator(
    {
        "type": "object",
        "properties": {
            "id": {"type": "string", "pattern": r"\A[\w.-]+\Z"},
            "status": {"const": "open"},
        },
        "required": ["id", "status"],
    }
)


class WorkdirError(RuntimeError):
    """Der Arbeitsordner konnte nicht angelegt werden."""


@app.command("init")
def init(
    directory: Annotated[Path, typer.Argument(help="Zielordner.")],
    bead_title: Annotated[
        str, typer.Option(help="Titel des Vorgangs.")
    ],
    bead_description: Annotated[
        str,
        typer.Option(help="Beschreibung des Vorgangs (sonst Titel)."),
    ] = "",
    prefix: Annotated[
        str | None,
        typer.Option(help="Beads-Präfix (sonst Ordnername)."),
    ] = None,
    copy: Annotated[
        list[Path] | None,
        typer.Option(help="Eingabedatei, wiederholbar."),
    ] = None,
    handoff_max_chars: Annotated[
        int | None,
        typer.Option(min=1, help="Grenze der Basisübergabe."),
    ] = None,
    profile_from: Annotated[
        Path | None, typer.Option(help="Anwenderprofil (TOML).")
    ] = None,
    profile_out: Annotated[
        Path | None, typer.Option(help="Neues Profil für den Start.")
    ] = None,
    access_profile: Annotated[
        Access | None,
        typer.Option(help="Zugriff im neuen Profil (sonst write)."),
    ] = None,
    as_json: Annotated[
        bool, typer.Option("--json", help="Ausgabe als JSON-Objekt.")
    ] = False,
) -> None:
    """Git-Repo, Spiegelvorgang und Eingaben für einen Lauf anlegen."""
    try:
        target = directory.absolute()
        _require_empty_target(target)
        target = target.resolve()
        files = copy or []
        _check_inputs(files)
        if not bead_title.strip():
            raise WorkdirError("--bead-title braucht einen Titel")
        described = bool(bead_description.strip())
        description = bead_description if described else bead_title
        profile = workdir_profile.prepare(
            profile_from, profile_out, access_profile, target,
            bead_title,
        )
        bead = _initialize(
            target,
            bead_title,
            description,
            prefix,
            files,
            handoff_max_chars,
            profile,
        )
    except (
        WorkdirError, workdir_profile.ProfileError, GitError, OSError
    ) as exc:
        typer.echo(f"{directory}: {exc}", err=True)
        raise typer.Exit(1) from exc
    _report(bead, target, profile.path if profile else None, as_json)


def _report(
    bead: str, target: Path, profile: Path | None, as_json: bool
) -> None:
    if as_json:
        out = str(profile) if profile else None
        result = {"bead": bead, "path": str(target), "profile": out}
        typer.echo(json.dumps(result))
        return
    typer.echo(f"Vorgang: {bead}")
    typer.echo(f"Pfad: {target}")
    if profile:
        typer.echo(f"Profil: {profile}")


def _require_empty_target(target: Path) -> None:
    if target.is_symlink() or (
        target.exists()
        and (not target.is_dir() or next(target.iterdir(), None))
    ):
        raise WorkdirError("Ziel ist kein leerer Ordner")


def _check_inputs(files: list[Path]) -> None:
    names: set[str] = set()
    for source in files:
        if not source.is_file():
            raise WorkdirError(
                f"Eingabe fehlt oder ist keine Datei: {source}"
            )
        if source.name in names:
            raise WorkdirError(f"Mehrere Eingaben heißen {source.name}")
        names.add(source.name)


def _initialize(
    target: Path,
    title: str,
    description: str,
    prefix: str | None,
    files: list[Path],
    limit: int | None,
    profile: workdir_profile.NewProfile | None,
) -> str:
    author = _configured_author()
    target.parent.mkdir(parents=True, exist_ok=True)
    existing = target.is_dir()
    with TemporaryDirectory(
        prefix=".ki-dev-workdir-",
        dir=target if existing else target.parent,
    ) as tmp:
        repo = Path(tmp) / target.name
        repo.mkdir()
        basis = _init_git(repo, author, limit)
        _init_beads(
            repo, target.name if prefix is None else prefix, basis
        )
        bead = _create_bead(repo, title, description)
        _copy_inputs(repo, files)
        with workdir_profile.created(profile):
            if existing:
                _publish_in_existing_directory(repo, target)
            else:
                repo.rename(target)
    return bead


def _publish_in_existing_directory(repo: Path, target: Path) -> None:
    # Der Aufruf kann aus dem Zielordner selbst kommen. Er bleibt
    # daher erhalten. Verzeichnisse und Dateien exklusiv anlegen.
    if any(path != repo.parent for path in target.iterdir()):
        raise WorkdirError("Zielordner wurde inzwischen befüllt")
    with ExitStack() as restore:
        for source in repo.iterdir():
            destination = target / source.name
            if source.is_dir():
                destination.mkdir()
                try:
                    source.rename(destination)
                except OSError:
                    destination.rmdir()
                    raise
                restore.callback(destination.rename, source)
            else:
                destination.hardlink_to(source)
                restore.callback(destination.unlink)
        restore.pop_all()


def _configured_author() -> tuple[str, str]:
    try:
        _, ident = run_git(
            Path.cwd(),
            "var",
            "GIT_AUTHOR_IDENT",
            config=_GIT_CONFIG | {"user.useConfigOnly": "true"},
        )
    except GitError as exc:
        raise WorkdirError(
            f"Git-Autor nicht ermittelbar ({exc}). "
            "Setze git config user.name und user.email."
        ) from exc
    name, _, rest = ident.partition(" <")
    email, _, _ = rest.partition(">")
    if not name.strip() or not email.strip():
        raise WorkdirError(
            "Git-Autor braucht einen Namen und eine E-Mail"
        )
    return name, email


def _init_git(
    repo: Path, author: tuple[str, str], limit: int | None
) -> str:
    _git(
        repo, "init", "--quiet", "--template=",
        f"--initial-branch={workdir_profile.BRANCH}",
    )
    _git(repo, "config", "--local", "user.name", author[0])
    _git(repo, "config", "--local", "user.email", author[1])
    if limit is not None:
        (repo / CONFIG_FILE).write_text(
            f"[{CONFIG_TABLE}]\n{CONFIG_KEY} = {limit}\n",
            encoding="utf-8",
        )
        _git(repo, "add", "--force", "--", str(CONFIG_FILE))
    guidelines = repo / GUIDELINE_FILE
    guidelines.parent.mkdir()
    guidelines.write_text(f"{NO_GUIDELINES}\n", encoding="utf-8")
    _git(repo, "add", "--force", "--", str(GUIDELINE_FILE))
    _git(repo, "commit", "--quiet", "-m", "Basis")
    return _git(repo, "rev-parse", "HEAD")


def _init_beads(repo: Path, prefix: str, basis: str) -> None:
    _bd(
        repo,
        "init",
        "--quiet",
        "--non-interactive",
        "--remote=",
        f"--prefix={prefix}",
    )
    if not (repo / ".beads").is_dir():
        raise WorkdirError(
            "bd init hat keinen lokalen Speicher angelegt"
        )
    _set_field_limits(repo)
    for name in _AGENT_FILES:
        (repo / name).unlink(missing_ok=True)
    for name in _AGENT_DIRS:
        path = repo / name
        if path.is_dir():
            rmtree(path)
    # Git liefert 5, wenn der lokale Schlüssel fehlt.
    run_git(
        repo,
        "config",
        "--local",
        "--unset-all",
        "core.hooksPath",
        retcode=(0, 5),
    )
    _git(repo, "add", "--all")
    commit = (
        "commit",
        "--quiet",
        "--allow-empty",
        "-m",
        "Beads einrichten",
    )
    if _git(repo, "rev-parse", "HEAD") != basis:
        # bd kann seine Initialisierung bereits committet haben.
        _git(repo, *commit, "--amend")
    else:
        _git(repo, *commit)


def _set_field_limits(repo: Path) -> None:
    for field in LIMITED_FIELDS:
        _bd(
            repo,
            "config set",
            f"{LIMIT_PREFIX}{field}",
            str(_FIELD_MAX_CHARS),
        )
    _bd(repo, "config set", REJECT_SWITCH, REJECT_VALUE)


def _create_bead(repo: Path, title: str, description: str) -> str:
    raw = _bd(
        repo,
        "create",
        "--json",
        "--status",
        "open",
        f"--title={title}",
        f"--description={description}",
    )
    try:
        bead = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise WorkdirError(
            "bd create lieferte kein gültiges JSON"
        ) from exc
    if not _CREATED_BEAD.is_valid(bead):
        raise WorkdirError(
            "bd create lieferte keinen offenen Vorgang mit ID"
        )
    return bead["id"]


def _copy_inputs(repo: Path, files: list[Path]) -> None:
    for source in files:
        destination = repo / source.name
        if destination.exists() or destination.is_symlink():
            raise WorkdirError(
                f"Eingabeziel ist bereits belegt: {source.name}"
            )
        copyfile(source, destination)


def _git(repo: Path, *args: str) -> str:
    _, output = run_git(repo, *args, config=_GIT_CONFIG)
    return output.strip()


def _bd(repo: Path, command: str, *args: str) -> str:
    # bd ruft selbst Git auf. Auch aus einem Git-Hook heraus sollen
    # beide Programme ausschließlich mit dem neuen Repo arbeiten.
    git_vars = _git(repo, "rev-parse", "--local-env-vars").splitlines()
    with local.env(BEADS_DIR=str(repo / ".beads")):
        for name in (*git_vars, "BEADS_DB"):
            local.env.pop(name, None)
        for name in local.env.getdict():
            if name.startswith(("BEADS_DOLT_", "BEADS_SYNC_")):
                local.env.pop(name)
        return _run_bd(repo, command, *args)


def _run_bd(repo: Path, command: str, *args: str) -> str:
    label = f"bd {command}"
    try:
        process = local[BD_PROGRAM][
            *command.split(), "--sandbox", *args
        ].popen(cwd=repo)
    except CommandNotFound:
        raise WorkdirError(
            f"{label}: bd wurde nicht gefunden"
        ) from None
    except OSError:
        raise WorkdirError(
            f"{label}: Prozessstart fehlgeschlagen"
        ) from None

    # Plumbum würde bei der Dekodierung ungültige Bytes verwerfen.
    process.custom_encoding = None
    try:
        code, stdout, _ = run_proc(process, None, _BD_TIMEOUT)
    except ProcessTimedOut:
        raise WorkdirError(
            f"{label}: Zeitgrenze von {_BD_TIMEOUT} s überschritten"
        ) from None
    if code != 0:
        raise WorkdirError(f"{label}: Exitstatus {code}")
    try:
        return cast(bytes, stdout).decode("utf-8")
    except UnicodeDecodeError:
        raise WorkdirError(
            f"{label}: Ausgabe ist kein gültiges UTF-8"
        ) from None
