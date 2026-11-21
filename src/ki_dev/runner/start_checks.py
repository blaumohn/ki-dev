"""Prüfungen der Voraussetzungen beim Start eines Laufs."""

from pathlib import Path

from ki_dev.flow.model import Flow


def missing_recheck(
    flow: Flow, recheck: object, operation: str,
) -> bool:
    return recheck is None and any(
        binding.do == operation for binding in flow.bindings.values()
    )


def criteria_checks(
    flow: Flow, checks, *, operation, config_file, config_table,
    load_config, read_toml, config_error,
):
    """Wirksame Prüfbefehle für die Startprüfung der Kriterien;
    ``None`` bei Abläufen ohne Vorlauf. Fehlt die Projekttabelle, hat
    kein Befehl einen Eintrag. Ungültige Konfiguration meldet der
    Vorlauf wie bisher."""
    if not any(b.do == operation for b in flow.bindings.values()):
        return None
    if checks is not None:
        return checks
    root = Path.cwd()
    try:
        (root / config_file).stat()
        if not _has_preflight_table(
            root, config_file, config_table, read_toml
        ):
            return ()
        return load_config(root).checks
    except FileNotFoundError:
        return ()
    except (OSError, OverflowError, config_error):
        return None


def _has_preflight_table(
    root: Path, config_file, config_table, read_toml,
) -> bool:
    table: object = read_toml(root / config_file)
    for key in config_table.split("."):
        if not isinstance(table, dict) or key not in table:
            return False
        table = table[key]
    return True
