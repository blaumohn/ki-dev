"""Zugang der Claude-CLI: Abo-Anmeldung oder API-Schlüssel.

Der API-Schlüssel ist ein Notfallzugang, wenn das Abo-Kontingent knapp
ist. Er gilt nur, wenn ``KI_DEV_CLAUDE_AUTH=api-key`` ihn für den
ki-dev-Prozess ausdrücklich wählt; ohne die Variable bleibt alles beim
Abo. Der Schlüssel steht in
``$XDG_CONFIG_HOME/ki-dev/anthropic-api-key``, nie im Image, im Repo
oder in einer Übergabe. Ein eigener Schlüssel für ki-dev hält dessen
Verbrauch von anderen Verwendungen des Guthabens getrennt
(ki-dev-ablauf-1uv2).

Modus 600 schützt nur vor anderen Benutzern des Rechners. Der
Dev-Benutzer und seine Agenten können den Schlüssel lesen: lokal die
Datei, im Container die Umgebung des Aufrufs. Das ist nicht schlechter
als die eingebundene Anmeldung in ``~/.claude``; wirksamer Schutz ist
Sache des Sicherheitsmoduls (ki-dev-ablauf-6ixb).
"""

from __future__ import annotations

import json
import stat
from collections.abc import Mapping
from pathlib import Path

SWITCH = "KI_DEV_CLAUDE_AUTH"
SUBSCRIPTION = "abo"
API_KEY = "api-key"
KEY_VARIABLE = "ANTHROPIC_API_KEY"
# Wert von ``apiKeySource`` im ``init``-Ereignis von ``stream-json``,
# wenn die CLI den Schlüssel aus KEY_VARIABLE verwendet (beobachtet mit
# Claude Code 2.1.332; die Abo-Anmeldung meldet einen anderen Wert).
KEY_SOURCE = "ANTHROPIC_API_KEY"


class ClaudeAuthError(ValueError):
    """Gewählter Zugang ist nicht nutzbar; kein Aufruf ohne ihn."""


def key_file(environ: Mapping[str, str]) -> Path:
    """Ort der Schlüsseldatei; leeres XDG_CONFIG_HOME gilt als nicht
    gesetzt."""
    base = environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "ki-dev" / "anthropic-api-key"


def chosen_api_key(environ: Mapping[str, str]) -> str | None:
    """Schlüssel, wenn ``KI_DEV_CLAUDE_AUTH=api-key`` gilt, sonst
    ``None`` (Abo). Eine unbrauchbare Wahl oder Datei ist ein Fehler,
    kein stiller Rückfall auf das Abo."""
    mode = environ.get(SWITCH) or SUBSCRIPTION
    if mode == SUBSCRIPTION:
        return None
    if mode != API_KEY:
        raise ClaudeAuthError(
            f"{SWITCH}={mode!r}: erlaubt sind {SUBSCRIPTION!r} und "
            f"{API_KEY!r}"
        )
    path = key_file(environ)
    try:
        info = path.stat()
    except FileNotFoundError:
        raise ClaudeAuthError(
            f"{SWITCH}={API_KEY}: Schlüsseldatei {path} fehlt; mit dem "
            "Schlüssel in einer Zeile anlegen, Modus 600"
        ) from None
    if not stat.S_ISREG(info.st_mode):
        raise ClaudeAuthError(
            f"{SWITCH}={API_KEY}: {path} ist keine Datei"
        )
    if info.st_mode & 0o077:
        raise ClaudeAuthError(
            f"{SWITCH}={API_KEY}: {path} ist für andere lesbar "
            f"(Modus {stat.S_IMODE(info.st_mode):o}); chmod 600"
        )
    key = path.read_text(encoding="utf-8").strip()
    if not key or any(char.isspace() for char in key):
        raise ClaudeAuthError(
            f"{SWITCH}={API_KEY}: {path} muss genau einen Schlüssel "
            "ohne Leerzeichen enthalten"
        )
    return key


def key_source(stdout: str) -> str | None:
    """``apiKeySource`` des ``init``-Ereignisses in ``stream-json``;
    ``None`` ohne solches Ereignis."""
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if (
            isinstance(event, dict)
            and event.get("type") == "system"
            and event.get("subtype") == "init"
        ):
            source = event.get("apiKeySource")
            return source if isinstance(source, str) else None
    return None
