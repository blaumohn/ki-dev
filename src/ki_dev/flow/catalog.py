"""Gemeinsame Katalogteile ohne stille Überschreibungen vereinen."""

from ki_dev.flow.contract import FlowError


def merge_shared(left: object, right: object, path: str) -> object:
    if isinstance(left, dict) and isinstance(right, dict):
        result = dict(left)
        for key, value in right.items():
            result[key] = (
                merge_shared(result[key], value, f"{path}.{key}")
                if key in result else value
            )
        return result
    if isinstance(left, list) and isinstance(right, list):
        return left + [value for value in right if value not in left]
    if left == right:
        return left
    raise FlowError(f"pattern_catalog: {path}: widersprüchlich")


def require_patterns(library: dict, resource: object) -> None:
    """Ein Musterkatalog trägt ``[pattern]``; sonst nennt der
    Ladefehler Datei und Schlüssel."""
    if "pattern" not in library:
        raise FlowError(
            f"pattern_catalog: {resource}: Schlüssel [pattern] fehlt"
        )


def merge_vocabulary(
    shared: dict, own: object, catalog: str
) -> dict:
    """Vokabular des Katalogs um eigene Namen des Ablaufs ergänzen.
    Ein Name, den der Katalog schon führt, ist ein Ladefehler: der
    Ablauf überschreibt keinen gemeinsamen Teil."""
    if not isinstance(own, dict):
        raise FlowError("vocabulary: kein Abschnitt")
    result = {key: list(value) for key, value in shared.items()}
    for key, names in own.items():
        if not isinstance(names, list):
            raise FlowError(f"vocabulary.{key}: keine Liste")
        known = result.setdefault(key, [])
        for name in names:
            if name in known:
                raise FlowError(
                    f"vocabulary.{key}: {name} steht schon in "
                    f"pattern_catalog {catalog}"
                )
            known.append(name)
    return result


def merge_names(
    shared: object, own: object, key: str, catalog: str
) -> object:
    """``roles`` (Tabelle) oder ``final`` (Liste) des Katalogs um neue
    Namen des Ablaufs ergänzen. Ein Name, den der Katalog schon führt,
    ist ein Ladefehler wie bei :func:`merge_vocabulary`."""
    if type(own) is not type(shared) or not isinstance(
        own, (dict, list)
    ):
        raise FlowError(
            f"{key}: andere Form als in pattern_catalog {catalog}"
        )
    for name in own:
        if name in shared:
            raise FlowError(
                f"{key}: {name} steht schon in pattern_catalog "
                f"{catalog}"
            )
    if isinstance(own, dict):
        return {**shared, **own}
    return [*shared, *own]
