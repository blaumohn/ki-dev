"""Laufdaten nach einer Turn-Antwort fortschreiben."""

from collections.abc import Mapping, MutableMapping


def apply_turn_update(
    data: MutableMapping[str, object],
    update: Mapping[str, object],
) -> None:
    """Das Update einer Turn-Antwort übernehmen: jeden Schlüssel
    setzen. ``None`` ist ein Wert, nie ein Löschbefehl; was er
    bedeutet, entscheidet der Empfänger."""
    for key, value in update.items():
        data[key] = value


def with_turn_update(
    data: Mapping[str, object], update: Mapping[str, object]
) -> dict[str, object]:
    """Kopie von ``data`` mit angewendetem Turn-Update."""
    merged = dict(data)
    apply_turn_update(merged, update)
    return merged
