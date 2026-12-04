"""Datenvertrag und Konfiguration des deterministischen Vorlaufs."""

from __future__ import annotations

import math
import tomllib
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal, cast

from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError

from ki_dev.config_sources import ConfigSource

# Ort der Vorlauf-Konfiguration; maßgeblich für Laden, Fehlbefund und
# Auflistung (ki-dev config).
CONFIG_FILE = Path("pyproject.toml")
CONFIG_TABLE = "tool.ki-dev.handoff.preflight"
_TABLE_KEYS = tuple(CONFIG_TABLE.split("."))
CONFIG_SOURCE = ConfigSource(
    "Lauf (Vorlauf)", str(CONFIG_FILE), CONFIG_TABLE, CONFIG_FILE
)

Status = Literal["pass", "fail", "omitted", "skipped", "deferred"]

# Prüfstufe eines Profileintrags ([[tests]] stage): round läuft in jedem
# Vorlauf, final erst im Schlussvorlauf nach einem PASS.
Stage = Literal["round", "final"]
STAGES: tuple[Stage, ...] = ("round", "final")
DEFAULT_STAGE: Stage = "round"


class PreflightConfigError(ValueError):
    """Aufruf/Bead/Konfiguration ungültig; keine Schreibwirkung."""


class PreflightConfigMissing(PreflightConfigError):
    """Die Projektdatei oder die Vorlauftabelle fehlt."""


class PreflightExecutionError(RuntimeError):
    """Vorlauf konnte nicht kontrolliert abgeschlossen werden.

    Artefaktfehler, die keinem einzelnen konfigurierten Befehl
    zuzuordnen sind; führt nie zu einer Übergabe.
    ``partial_results`` trägt die bis zum Fehler bereits gelaufenen
    Befehle (auch bestandene, nicht zurückgesetzte Korrekturen), damit
    sie trotz des Fehlers sichtbar bleiben statt verworfen zu werden.
    """

    def __init__(
        self,
        message: str,
        partial_results: tuple[CommandResult, ...] = (),
    ) -> None:
        super().__init__(message)
        self.partial_results = partial_results


@dataclass(frozen=True)
class CommandSpec:
    """Ein Korrektur- oder Prüfbefehl aus der Projektkonfiguration.

    ``added`` nennt die per ``--preflight-args`` an ``argv``
    angehängten Argumente (bereits in ``argv`` enthalten); leer ohne
    Ergänzung. ``skip_reason`` ist der Grund aus ``--preflight-skip``;
    eine Prüfung mit Grund startet nicht. ``stage`` ``final`` stellt
    die Prüfung im gewöhnlichen Vorlauf zurück. ``base_check``
    ``False`` nimmt sie von der Basisprüfung des Starts aus.
    """

    name: str
    argv: tuple[str, ...]
    timeout_s: float
    added: tuple[str, ...] = ()
    skip_reason: str | None = None
    stage: Stage = DEFAULT_STAGE
    base_check: bool = True


@dataclass(frozen=True)
class PreflightConfig:
    corrections: tuple[CommandSpec, ...]
    checks: tuple[CommandSpec, ...]


@dataclass(frozen=True)
class CommandResult:
    name: str
    argv: tuple[str, ...]
    status: Status
    exit_code: int | None
    bounded_detail: str
    omitted: bool
    added: tuple[str, ...] = ()
    skip_reason: str | None = None


CommandRunner = Callable[[Path, CommandSpec], CommandResult]


@dataclass(frozen=True)
class PreflightReport:
    """``valid`` heißt: Grundlage für eine erfolgreiche Review-Übergabe.

    ``started_at`` nennt den Beginn des Vorlaufs. Der Bericht selbst
    enthält keinen Stand; den hält der Planungsablauf neben ihm fest
    und vergleicht ihn beim Eingang einer PASS-Antwort.
    """

    started_at: str
    commands: tuple[CommandResult, ...]
    valid: bool
    artifact: Path

    @property
    def partial(self) -> bool:
        """Teillauf: Zusatzargumente oder ausgelassene Prüfungen.

        Unabhängig von ``valid`` (Übergabefähigkeit): Ein bestandener
        Teillauf erlaubt ein Zwischenreview, aber keinen PASS.
        """
        return is_partial(self.commands)

    @property
    def deferred(self) -> tuple[str, ...]:
        """Namen der bis zum Schlussvorlauf zurückgestellten Prüfungen.

        Kein Teillauf: Ein Review darf PASS geben, das dann den
        Schlussvorlauf mit allen Prüfungen auslöst.
        """
        return tuple(
            item.name for item in self.commands
            if item.status == "deferred"
        )


def report_data(report: PreflightReport) -> dict[str, object]:
    """Bericht als JSON-Daten (dauerhaftes Ergebnis der Operation)."""
    return {
        "started_at": report.started_at,
        "commands": [
            {
                **asdict(item),
                "argv": list(item.argv),
                "added": list(item.added),
            }
            for item in report.commands
        ],
        "valid": report.valid,
        "artifact": str(report.artifact),
    }


def report_of(data: Mapping[str, object]) -> PreflightReport:
    """Bericht aus seinen JSON-Daten (:func:`report_data`)."""
    commands = cast(list[dict], data["commands"])
    return PreflightReport(
        str(data["started_at"]),
        tuple(
            CommandResult(
                **{
                    **item,
                    "argv": tuple(item["argv"]),
                    "added": tuple(item["added"]),
                }
            )
            for item in commands
        ),
        bool(data["valid"]),
        Path(str(data["artifact"])),
    )


def is_partial(commands: Iterable[CommandResult]) -> bool:
    """Gemeinsame Teillauf-Regel für Bericht und Prüfartefakt."""
    return any(
        item.added or item.status == "skipped" for item in commands
    )


# Strukturregeln (Typen, Pflichtfelder, Listenformen) stehen als
# JSON Schema beim zuständigen Vertrag; geprüft werden die bereits
# geparsten TOML-Tabellen im Speicher. Unbekannte Felder bleiben
# bewusst erlaubt: Der Vorlauf liest eine fremde pyproject.toml und
# darf zusätzliche Projektangaben nicht zum Konfigurationsfehler
# machen.
# Gemeinsame Regel für argv aus der Konfiguration und für per
# --preflight-args ergänzte Argumente (ki_dev.ops.checks.options).
ARGV_SCHEMA = {
    "type": "array",
    "minItems": 1,
    "items": {"type": "string", "minLength": 1},
}

_COMMAND_SCHEMA = {
    "type": "object",
    "required": ["name", "argv", "timeout_s"],
    "properties": {
        "name": {"type": "string", "minLength": 1, "pattern": r"\S"},
        "argv": ARGV_SCHEMA,
        "timeout_s": {"type": "number", "exclusiveMinimum": 0},
    },
}

_PREFLIGHT_SCHEMA = {
    "type": "object",
    "required": ["checks"],
    "properties": {
        "corrections": {"type": "array", "items": _COMMAND_SCHEMA},
        "checks": {
            "type": "array",
            "minItems": 1,
            "items": _COMMAND_SCHEMA,
        },
    },
}

# Bereinigte Diagnose je Schemaregel: Der Text stammt aus dem Schema,
# nie aus der gelesenen Konfiguration; Rohwerte erscheinen nicht.
_RULE_DIAGNOSES = {
    "minItems": "ist leer",
    "minLength": "ist leer",
    "pattern": "enthält nur Leerraum",
    "exclusiveMinimum": "muss größer als 0 sein",
}


def load_preflight_config(project_root: Path) -> PreflightConfig:
    """Lies ``tool.ki-dev.handoff.preflight`` aus ``pyproject.toml``.

    Die Tabelle muss mindestens einen Prüfbefehl unter ``checks``
    enthalten.
    """
    raw = _read_preflight_table(project_root / CONFIG_FILE)
    table = _validate_structure(raw)
    corrections = _commands(table.get("corrections", ()), "corrections")
    checks = _commands(table["checks"], "checks")
    _check_unique_names((*corrections, *checks))
    return PreflightConfig(corrections=corrections, checks=checks)


def _read_preflight_table(path: Path) -> object:
    """Die Tabelle im Dokument finden; ihr Inhalt wird nicht geprüft.

    Das ist reines Nachschlagen der Fundstelle, keine Validierung: Der
    Datenvertrag der gefundenen Tabelle steht im Schema.
    """
    table: object = read_toml(path)
    for key in _TABLE_KEYS:
        if not isinstance(table, dict) or key not in table:
            raise PreflightConfigMissing(
                f"{CONFIG_TABLE} fehlt in {path}"
            )
        table = table[key]
    return table


def read_toml(path: Path) -> object:
    """TOML-Datei lesen; Lese-, UTF-8- und Syntaxfehler als
    ``PreflightConfigError``. Auch für die Grenze der
    Rückmeldung."""
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise PreflightConfigMissing(
            f"{path} nicht lesbar: {exc}"
        ) from exc
    except OSError as exc:
        raise PreflightConfigError(
            f"{path} nicht lesbar: {exc}"
        ) from exc
    except UnicodeDecodeError as exc:
        raise PreflightConfigError(
            f"{path} ist nicht als UTF-8 lesbar: {exc}"
        ) from exc
    try:
        return tomllib.loads(raw)
    except tomllib.TOMLDecodeError as exc:
        raise PreflightConfigError(
            f"{path} ist kein gültiges TOML: {exc}"
        ) from exc


def _validate_structure(table: object) -> dict:
    if isinstance(table, dict) and "checks" not in table:
        raise PreflightConfigError(
            f"{CONFIG_TABLE}.checks fehlt; mindestens eine Prüfung ist "
            "für eine erfolgreiche Review-Übergabe erforderlich"
        )
    try:
        Draft202012Validator(_PREFLIGHT_SCHEMA).validate(table)
    except ValidationError as exc:
        raise PreflightConfigError(_diagnosis(exc)) from exc
    # ``type: object`` im Schema hat den Typ bereits erzwungen; hier
    # wird er nicht erneut geprüft, nur zugesichert.
    return cast(dict, table)


def _diagnosis(error: ValidationError) -> str:
    """Validierungsfehler in eine Diagnose mit Feldpfad übersetzen."""
    field = _field_path(error.absolute_path)
    if error.validator == "required":
        missing = ", ".join(
            key
            for key in error.validator_value
            if key not in error.instance
        )
        return f"{field}: Pflichtfeld fehlt: {missing}"
    if error.validator == "type":
        return f"{field}: muss vom Typ {error.validator_value} sein"
    # Auffangtext für Schemaregeln, die erst später hinzukommen: Der
    # Fehler bleibt sichtbar, nur die Regelbeschreibung fehlt dann.
    rule = _RULE_DIAGNOSES.get(str(error.validator), "ist ungültig")
    return f"{field}: {rule}"


def _field_path(path: Iterable[str | int]) -> str:
    parts = [CONFIG_TABLE]
    for step in path:
        parts.append(
            f"[{step}]" if isinstance(step, int) else f".{step}"
        )
    return "".join(parts)


def _commands(
    raw: Iterable[dict], field: str
) -> tuple[CommandSpec, ...]:
    return tuple(
        _command(item, f"{CONFIG_TABLE}.{field}[{index}]")
        for index, item in enumerate(raw)
    )


def _command(item: dict, label: str) -> CommandSpec:
    """Einen bereits strukturgeprüften Eintrag abschließend prüfen.

    Ergänzend zum Schema, weil sich diese Regeln dort nicht oder nicht
    unterscheidbar ausdrücken lassen: Ein einzelnes ``pattern`` kann
    NUL und CR/LF nicht getrennt melden, und ``exclusiveMinimum`` lässt
    ``inf``/``nan`` durch. Die Länge von argv ist nicht begrenzt.
    """
    argv = tuple(item["argv"])
    problem = argv_character_problem(argv)
    if problem:
        raise PreflightConfigError(f"{label}.argv {problem}")
    try:
        timeout_s = float(item["timeout_s"])
    except OverflowError as exc:
        raise PreflightConfigError(
            f"{label} ({item['name']}).timeout_s muss endlich sein"
        ) from exc
    _check_timeout_finite(timeout_s, label)
    return CommandSpec(item["name"], argv, timeout_s)


def argv_character_problem(argv: Sequence[str]) -> str | None:
    """Zeichenregel für argv; ``None`` heißt zulässig."""
    joined = "".join(argv)
    if "\x00" in joined:
        return "darf kein NUL-Zeichen enthalten"
    if "\r" in joined or "\n" in joined:
        return "darf kein Zeilenumbruchzeichen (CR/LF) enthalten"
    return None


def _check_timeout_finite(timeout_s: float, label: str) -> None:
    if not math.isfinite(timeout_s):
        raise PreflightConfigError(
            f"{label}.timeout_s muss endlich sein"
        )


def _check_unique_names(specs: tuple[CommandSpec, ...]) -> None:
    names = [spec.name for spec in specs]
    if len(names) != len(set(names)):
        raise PreflightConfigError(
            f"{CONFIG_TABLE}: name ist mehrfach vergeben"
        )
