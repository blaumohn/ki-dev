"""Profil eines Arbeitsordners aus dem Anwenderprofil erzeugen.

Das Anwenderprofil nennt Rollen, Prüfungen und Grenzen. Die Angaben zum
Arbeitsordner ergänzt ``ki-dev workdir init``; sie gelten für Abläufe
ohne Übernahme von Commits: ``target_workdir`` ist der Ordner selbst.
"""

from __future__ import annotations

import json
import os
import tomllib
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path

from ki_dev.adapter.executors.contract import Access

BRANCH = "main"
"""Erster Zweig des Arbeitsordners und Ziel in ``[finalization]``."""

_OWN_KEYS = ("workdir", "access_profile", "finalization")


class ProfileError(RuntimeError):
    """Das Profil kann so nicht erzeugt werden."""


@dataclass(frozen=True)
class NewProfile:
    """Geprüfter Zielpfad und fertiger Inhalt, noch nicht angelegt."""

    path: Path
    content: bytes


def prepare(
    source: Path | None,
    out: Path | None,
    access: Access | None,
    workdir: Path,
    title: str,
) -> NewProfile | None:
    """Optionen prüfen und Inhalt bilden, ohne etwas anzulegen.

    ``workdir`` ist der aufgelöste Zielordner. Ohne Profiloptionen gibt
    es kein Profil (``None``)."""
    if source is None and out is None:
        if access is not None:
            raise ProfileError(
                "--access-profile gilt nur mit --profile-from und "
                "--profile-out"
            )
        return None
    if source is None or out is None:
        raise ProfileError(
            "--profile-from und --profile-out gelten nur zusammen"
        )
    path = _free_path(out, workdir)
    text = _user_text(source)
    return NewProfile(
        path, _content(text, access or Access.WRITE, workdir, title)
    )


@contextmanager
def created(profile: NewProfile | None) -> Iterator[None]:
    """Profil exklusiv anlegen; scheitert der Block, wieder löschen.
    Ohne Profil läuft nur der Block."""
    if profile is None:
        yield
        return
    with ExitStack() as restore:
        with profile.path.open("xb") as file:
            restore.callback(profile.path.unlink, missing_ok=True)
            file.write(profile.content)
        yield
        restore.pop_all()


def _free_path(out: Path, workdir: Path) -> Path:
    path = out.absolute().resolve()
    # Auch ein Verweis ins Leere belegt das Ziel.
    if os.path.lexists(out) or path.exists():
        raise ProfileError(f"Profilziel besteht schon: {out}")
    if path.is_relative_to(workdir):
        raise ProfileError(
            f"Profilziel liegt im Zielordner: {out}"
        )
    if workdir.is_relative_to(path):
        raise ProfileError(
            f"Profilziel ist ein Elternordner des Ziels: {out}"
        )
    if not path.parent.is_dir():
        raise ProfileError(
            f"Elternordner des Profilziels fehlt: {out}"
        )
    return path


def _user_text(source: Path) -> bytes:
    try:
        text = source.read_bytes()
    except OSError as exc:
        raise ProfileError(
            f"Anwenderprofil nicht lesbar: {source} ({exc.strerror})"
        ) from exc
    try:
        values = tomllib.loads(text.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        # Die Meldung des Parsers kann Inhalte des Profils enthalten.
        raise ProfileError(
            f"Anwenderprofil ist kein gültiges TOML: {source}"
        ) from exc
    own = [key for key in _OWN_KEYS if key in values]
    if own:
        raise ProfileError(
            f"Anwenderprofil darf {', '.join(own)} nicht nennen, "
            f"workdir init setzt die Angaben selbst: {source}"
        )
    return text


def _content(
    text: bytes, access: Access, workdir: Path, title: str
) -> bytes:
    folder = _toml_string(str(workdir))
    head = (
        f"workdir = {folder}\n"
        f"access_profile = {_toml_string(access.value)}\n"
    )
    tail = (
        "\n[finalization]\n"
        f"target_workdir = {folder}\n"
        f"target_ref = {_toml_string(f'refs/heads/{BRANCH}')}\n"
        f"commit_message = {_toml_string(title)}\n"
    )
    newline = b"" if text.endswith(b"\n") or not text else b"\n"
    try:
        return head.encode() + text + newline + tail.encode()
    except UnicodeEncodeError as exc:
        raise ProfileError(
            "Zielpfad oder Titel ist kein gültiges Unicode und lässt "
            "sich nicht als TOML schreiben"
        ) from exc


def _toml_string(value: str) -> str:
    """Einzeiliger TOML-Text. Die JSON-Schreibweise passt dafür bis auf
    U+007F, das TOML nur maskiert zulässt."""
    return json.dumps(value, ensure_ascii=False).replace(
        "\x7f", "\\u007f"
    )
