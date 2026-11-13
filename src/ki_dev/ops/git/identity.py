"""Git-Identität vor der Finalisierung prüfen."""

from pathlib import Path

from ki_dev.ops.git.support import FinalizationFailure, _git

_PLATZHALTER_ADRESSEN = frozenset(
    {"ki-dev@example.invalid", "agent@ki-dev-ablauf.invalid"}
)
_ABHILFE = (
    'Abhilfe: git config user.name "Vorname Name" und '
    "git config user.email ADRESSE im Zielrepo setzen oder "
    "GIT_AUTHOR_NAME/GIT_AUTHOR_EMAIL (und GIT_COMMITTER_*) setzen"
)


def check_identity(name: str, email: str) -> None:
    """Weist leere und Platzhalteridentitäten mit Abhilfe zurück.

    Erlaubt bleiben beliebige andere Adressen, auch Testadressen wie
    ``test@example.invalid``."""
    problem = None
    if not name.strip() or not email.strip():
        problem = "Name oder E-Mail ist leer"
    elif "=" in (name.strip(), email.strip()):
        problem = (
            'Name oder E-Mail ist "=" (Muster: '
            "``git config user.name = Wert`` setzt den Schlüssel "
            'auf "=")'
        )
    elif "@" not in email:
        problem = "E-Mail enthält kein @"
    elif email.strip().lower() in _PLATZHALTER_ADRESSEN:
        problem = "E-Mail ist eine Platzhalteradresse"
    if problem:
        raise FinalizationFailure(
            f"ungültige Git-Identität {name!r} <{email}>: {problem}; "
            f"{_ABHILFE}"
        )


def _ident(repo: Path, which: str) -> tuple[str, str]:
    ident = _git(
        repo,
        "-c",
        "user.useConfigOnly=true",
        "var",
        which,
    )
    name, _, rest = ident.partition(" <")
    return name, rest.split(">", 1)[0]


def git_identity(repo: Path) -> tuple[str, str]:
    """Identität, mit der Git im Ziel committen würde (Konfiguration
    oder ``GIT_AUTHOR_*``), ohne geratenen Rechnernamen. Der Stand wird
    beim Einfrieren festgehalten: ``finalize_history`` bleibt so bei
    einer Wiederaufnahme idempotent. Fehlende oder Platzhalteridentität
    bricht mit Abhilfe ab."""
    try:
        name, email = _ident(repo, "GIT_AUTHOR_IDENT")
    except FinalizationFailure as exc:
        raise FinalizationFailure(
            f"{repo}: git config user.name und user.email fehlen; "
            "der integrierte Commit trägt diese Identität. "
            f"{_ABHILFE}"
        ) from exc
    try:
        check_identity(name, email)
        try:
            committer = _ident(repo, "GIT_COMMITTER_IDENT")
        except FinalizationFailure:
            # Der Commit setzt den Committer aus der eingefrorenen
            # Identität; ein unauflösbarer Committer schadet nicht.
            committer = None
        if committer is not None:
            check_identity(*committer)
    except FinalizationFailure as exc:
        raise FinalizationFailure(f"{repo}: {exc}") from exc
    return name, email


