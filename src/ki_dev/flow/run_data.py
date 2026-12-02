"""Laufdaten nach einer Turn-Antwort fortschreiben."""

from collections.abc import Mapping, MutableMapping


def apply_turn_update(
    data: MutableMapping[str, object],
    update: Mapping[str, object],
    *,
    keep_none: bool = False,
) -> None:
    """Das Update einer Turn-Antwort übernehmen: ein Schlüssel mit
    ``None`` bedeutet „in dieser Antwort nicht geliefert“ und entfernt
    den Schlüssel aus ``data``; alle anderen werden gesetzt. Das
    Ergebnis einer Bindung (``keep_none``) behält ``None`` als Wert."""
    for key, value in update.items():
        if value is None and not keep_none:
            data.pop(key, None)
        else:
            data[key] = value


def with_turn_update(
    data: Mapping[str, object], update: Mapping[str, object]
) -> dict[str, object]:
    """Kopie von ``data`` mit angewendetem Turn-Update."""
    merged = dict(data)
    apply_turn_update(merged, update)
    return merged
