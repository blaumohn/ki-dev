"""Claude-CLI-Adapter: neue oder bestehende Sitzung, ein Turn je Aufruf.

Der Adapter nutzt ausschliesslich die lokal installierte, bereits
angemeldete ``claude``-CLI; mit ``KI_DEV_CLAUDE_AUTH=api-key`` statt der
Anmeldung einen API-Schlüssel (claude_auth.py).
"""

from __future__ import annotations

import json
import os
import re
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import replace
from pathlib import Path

from ki_dev.tool_versions import load_tool_versions

from .base import CliAdapter
from .claude_auth import (
    KEY_SOURCE,
    KEY_VARIABLE,
    SWITCH,
    ClaudeAuthError,
    chosen_api_key,
    key_source,
)
from .claude_quota import (
    latest_account_quota,
    read_quota,
    store_quota,
)
from .claude_usage import claude_stream
from .contract import (
    Access,
    ContextMeasurement,
    ContextStatus,
    Measure,
    TurnRequest,
    TurnResult,
    TurnStatus,
)
from .metering import (
    claude_context_tokens,
    claude_result,
    missing_result,
)
from .quota_contract import (
    QuotaMeasurement,
    QuotaStatus,
)
from .raw_session_reads import raw_session_reads

# Gemeinsamer Versionsstand fuer Build und Laufzeit.
CLI_VERSION = load_tool_versions()["CLAUDE_VERSION"]

# Beobachtetes Format von ``claude --version``, z. B.
# "2.1.272 (Claude Code)".
_VERSION_OUTPUT = re.compile(r"^(\S+)\s+\(Claude Code\)")

# Letzter 5h-Messwert je Sitzung, geschrieben nach jedem Turn.
DEFAULT_QUOTA_DIR = Path.home() / ".cache/ki-dev/claude-quota"
# Dateizugriff als Claude-Rechte: außerhalb des Containers nur
# Lesewerkzeuge; im Container gelten dessen Rechte samt Shell.
# Schreiben mit automatisch angenommenen Dateiaenderungen;
# ``HOST`` gibt ohne Rueckfragen auch die Shell frei.
_ACCESS_ARGS = {
    Access.READ: ["--tools", "Read,Grep,Glob"],
    Access.WRITE: ["--permission-mode", "acceptEdits"],
    Access.HOST: ["--permission-mode", "bypassPermissions"],
}
# Werkzeuge für Unter-Agenten, für jede Rolle, Zugriffsart und jeden
# Prozess gesperrt: Eine Bitte in der Übergabe wirkt nur, wenn das
# Modell sie befolgt (ki-dev-ablauf-sh1k). Claude Code 2.1.332 nennt
# das Agent-Werkzeug im ``init``-Ereignis noch ``Task``; die Sperre
# von ``Agent`` entfernt es dort ebenfalls, ``Task`` steht als der
# dort gezeigte Name trotzdem mit in der Liste.
_SUBAGENT_TOOLS = ("Agent", "Workflow", "Task")


class ClaudeCliAdapter(CliAdapter):
    """Ein Turn in einer Claude-Code-Sitzung: ohne ``session_id``
    legt ``--session-id`` eine neue mit selbst gewaehlter UUID an, sonst
    setzt ``--resume`` die genannte fort.

    Die Kontextvorpruefung selbst ist keine Aufgabe dieses Adapters
    mehr: ``measure_context`` liefert nur den Messwert, Freigabe/Halt
    entscheidet der Ausführer (``runner/run.toml``, ``within_limits``;
    ki-dev-ablauf-agu). Ein Adapter darf ueber sein eigenes Ergebnis
    nicht selbst befinden, ob der naechste Aufruf stattfindet.
    """

    name = "claude-cli"
    capabilities = frozenset({
        Measure.CONTEXT, Measure.QUOTA, Measure.BUDGET,
    })
    cli_version_pin = CLI_VERSION
    locks_subagents = True
    answer_schema_cached = True

    @property
    def default_executable(self) -> str:
        return "claude"

    def measure_context(self, session_id: str) -> ContextMeasurement:
        try:
            tokens = claude_context_tokens(
                session_id, Path.home() / ".claude/projects"
            )
        except (OSError, ValueError) as exc:
            return ContextMeasurement(
                ContextStatus.UNAVAILABLE, detail=str(exc)
            )
        return ContextMeasurement(ContextStatus.MEASURED, tokens=tokens)

    def __init__(
        self,
        *,
        quota_dir: Path | None = None,
        clock: Callable[[], float] = time.time,
        environ: Mapping[str, str] | None = None,
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)
        self.quota_dir = quota_dir or DEFAULT_QUOTA_DIR
        self.clock = clock
        self._environ = os.environ if environ is None else environ

    def api_key(self) -> str | None:
        """Gewählter API-Schlüssel, ``None`` beim Abo; liest die Datei
        je Aufruf, damit ein Wechsel ohne Neustart gilt."""
        return chosen_api_key(self._environ)

    def measure_quota(self, session_id: str | None) -> QuotaMeasurement:
        """Letzter 5h-Wert aus der Antwort des vorigen Turns.

        Claude liefert den Wert verbrauchsfrei nur mit einer Antwort
        (``rate_limit_event`` in ``stream-json``), nie vorab. Darum
        ``PENDING`` vor dem ersten Turn (auch einer neuen Sitzung) und
        nach einem Fensterwechsel; ein Turn ohne Messwert laesst den
        letzten Wert stehen. In diesen Faellen gilt der juengste
        frische Wert einer anderen Sitzung des Kontos (``ACCOUNT``),
        sonst ``PENDING``.
        """
        try:
            if self.api_key() is not None:
                # Kein Fünfstundenfenster: Grenze sind die Kosten
                # (max_claude_cost_usd); kein Abo-Wert gilt hier.
                return QuotaMeasurement(
                    QuotaStatus.PENDING,
                    detail=f"API-Schlüssel ({SWITCH}): kein "
                    "Abo-Kontingent",
                )
        except ClaudeAuthError as exc:
            return QuotaMeasurement(
                QuotaStatus.UNAVAILABLE, detail=str(exc)
            )
        now = self.clock()
        if session_id is None:
            own = QuotaMeasurement(
                QuotaStatus.PENDING,
                detail="neue Sitzung; Messung nach dem ersten Turn",
            )
        else:
            own = read_quota(self._quota_path(session_id), now)
        if own.status is not QuotaStatus.PENDING:
            return own
        account = latest_account_quota(self.quota_dir, now)
        if account.status is QuotaStatus.ACCOUNT:
            return account
        return replace(own, detail=f"{own.detail}; {account.detail}")

    def _quota_path(self, session_id: str) -> Path:
        return self.quota_dir / f"{session_id}.json"

    def _store_quota(
        self, session_id: str, quota: tuple[float, int] | None
    ) -> None:
        if quota is None or self.api_key() is not None:
            # Turn ohne Messwert (Abbruch, Fehler): letzter Wert gilt.
            # Ein Turn über den API-Schlüssel misst kein Abo-Fenster.
            return
        store_quota(
            self._quota_path(session_id), quota, int(self.clock())
        )

    def parse_version(self, raw: str) -> str | None:
        match = _VERSION_OUTPUT.match(raw.strip())
        return match.group(1) if match else None

    def send_turn(self, request: TurnRequest) -> TurnResult:
        key = self.api_key()
        if key is not None:
            # Der Container übernimmt Variablen der Turn-Umgebung.
            request = replace(
                request, env={**request.env, KEY_VARIABLE: key}
            )
        if not request.budget:
            if request.session_id is None:
                # Die ID einer neuen Sitzung nennt nur ``stream-json``.
                raise ValueError(
                    "neue Claude-Sitzung nur mit TurnBudget "
                    "(stream-json)"
                )
            return super().send_turn(request)
        if request.session_id is None:
            request = replace(request, new_session_id=str(uuid.uuid4()))
        cli_version, result, turn_ran = self.send_metered_turn(request)
        if not turn_ran:
            return result
        stream = claude_stream(result.stdout)
        # Die Ablage gilt der angefragten oder der hier gewaehlten
        # Sitzung, auch wenn das result-Ereignis keine ID nennt.
        self._store_quota(
            request.session_id or request.new_session_id, stream.quota
        )
        session_id = request.session_id or _reported_session(
            stream.result_line
        )
        turn = claude_result(
            result,
            stream,
            session_id=session_id,
            cli_version=cli_version,
            # Die eigene Sitzung ist auch ohne result-Zeile bekannt.
            raw_sessions_read=raw_session_reads(
                stream.tool_uses,
                request.session_id or request.new_session_id,
                str(Path.home()),
            ),
        )
        if session_id is None and turn.ok:
            return missing_result(
                replace(
                    result, raw_sessions_read=turn.raw_sessions_read
                ),
                "Claude-Sitzungs-ID fehlt im result-Ereignis",
            )
        turn = replace(turn, session_id=session_id)
        source = key_source(result.stdout)
        if key is not None and source != KEY_SOURCE:
            return replace(
                turn,
                status=TurnStatus.NONZERO_EXIT,
                error=(
                    f"{SWITCH}: API-Schlüssel gewählt, die CLI meldet "
                    f"apiKeySource={source!r} statt {KEY_SOURCE!r}; "
                    "der Turn lief womöglich über das Abo"
                ),
            )
        return turn

    def build_argv(self, request: TurnRequest) -> list[str]:
        # Die Claude-CLI kennt ``--effort`` nativ (verifiziert mit
        # Claude Code 2.1.272; gueltige Stufen dort:
        # low/medium/high/xhigh/max). Die drei Vertragsstufen werden
        # unveraendert durchgereicht.
        argv = [
            "--print",
            "--output-format",
            "stream-json" if request.budget else "text",
            "--model",
            request.model,
            *_session_args(request),
            "--effort",
            request.effort.value,
        ]
        if request.access is not None and not (
            request.access is Access.READ
            and request.process is not None
        ):
            argv += _ACCESS_ARGS[request.access]
        # Variadische Option; die Nachricht geht über stdin, nicht
        # als Positionsargument, das sie schlucken könnte.
        if self.locks_subagents:
            argv += ["--disallowedTools", ",".join(_SUBAGENT_TOOLS)]
        if request.budget:
            argv += [
                "--verbose",
                "--max-turns",
                str(request.budget.max_turns),
                "--max-budget-usd",
                str(request.budget.max_budget_usd),
            ]
        if request.output_schema is not None:
            argv += ["--json-schema", json.dumps(request.output_schema)]
        return argv


def _session_args(request: TurnRequest) -> list[str]:
    if request.session_id is not None:
        return ["--resume", request.session_id]
    if request.new_session_id is None:
        raise ValueError("neue Claude-Sitzung ohne new_session_id")
    return ["--session-id", request.new_session_id]


def _reported_session(result_line: str) -> str | None:
    """Sitzungs-ID, die Claude im ``result``-Ereignis nennt; ``None``
    ohne auswertbares Ereignis (``claude_result`` meldet den Fehler)."""
    try:
        event = json.loads(result_line)
    except ValueError:
        return None
    if not isinstance(event, dict):
        return None
    session_id = event.get("session_id")
    if not isinstance(session_id, str) or not session_id:
        return None
    return session_id
