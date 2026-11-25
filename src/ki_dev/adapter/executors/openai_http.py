"""Transport ``openai-http``: ein Turn ist eine Chat-Completion.

Ein Modellserver mit OpenAI-kompatibler Schnittstelle
(``/v1/chat/completions``, etwa llama.cpp-Server, Ollama, MLX) erhält
den Turn-Prompt als einzige Nachricht; ein Antwortschema geht als
``response_format`` mit. Es gibt keine Sitzung, keine Werkzeuge und
keinen Dateizugriff: das Ergebnis steht allein im Antworttext. Wo der
Server läuft, liegt außerhalb von ki-dev.

Verbrauch kommt aus ``usage`` der Antwort, Kosten sind 0, die
Anbieterfamilie heißt ``local``; ein Kontingent gibt es nicht.
"""

from __future__ import annotations

import http.client
import json
import time
from collections.abc import Callable, Mapping
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from jsonschema import Draft202012Validator, validators

from ki_dev.usage import (
    CounterScope,
    TokenCounts,
    UsageEvent,
    UsageStatus,
)

from .contract import Measure, TurnResult, TurnStatus

NAME = "openai-http"
PROVIDER = "local"
CAPABILITIES: frozenset[Measure] = frozenset({Measure.BUDGET})

Post = Callable[[str, bytes, float], bytes]
"""URL, JSON-Body und Zeitgrenze → Body der Antwort (HTTP 2xx)."""


def post_json(url: str, body: bytes, timeout_s: float) -> bytes:
    """Ein POST an den Modellserver (Ein-/Ausgabegrenze); Fehler
    bleiben die Ausnahmen von ``urllib`` und ``http.client``."""
    request = Request(
        url, data=body, method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=timeout_s) as response:
        return response.read()


class OpenAIHttpAdapter:
    """Chat-Completions eines Modells an einem Modellserver."""

    name = NAME
    capabilities = CAPABILITIES

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        timeout_s: float,
        max_tokens: int | None = None,
        temperature: float = 0,
        post: Post = post_json,
    ) -> None:
        self.url = f"{base_url.rstrip('/')}/chat/completions"
        self.model = model
        self.timeout_s = timeout_s
        self.max_tokens = max_tokens
        self.temperature = temperature
        self._post = post

    def complete(
        self, prompt: str, output_schema: Mapping[str, object] | None
    ) -> TurnResult:
        """Ein Aufruf; jeder Fehler wird ein Ergebnis mit Grund."""
        body = json.dumps(self._body(prompt, output_schema)).encode()
        start = time.monotonic()
        try:
            raw = self._post(self.url, body, self.timeout_s)
        except (OSError, http.client.HTTPException) as exc:
            status, error = self._transport_error(exc)
            return _failed(status, error, time.monotonic() - start)
        return self._reply(raw, time.monotonic() - start)

    def _body(
        self, prompt: str, output_schema: Mapping[str, object] | None
    ) -> dict[str, object]:
        body: dict[str, object] = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": self.temperature,
        }
        if self.max_tokens is not None:
            body["max_tokens"] = self.max_tokens
        if output_schema is not None:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "answer", "schema": dict(output_schema),
                },
            }
        return body

    def _transport_error(
        self, exc: OSError | http.client.HTTPException
    ) -> tuple[TurnStatus, str]:
        """Nicht erreichbar heißt: der Server hat die Anfrage nie
        erhalten (kein Verbrauch). Eine Antwort mit Fehlerstatus oder
        eine abgebrochene Verbindung kann Verbrauch verursacht haben;
        der Antworttext bleibt ungenannt."""
        if isinstance(exc, HTTPError):
            return (
                TurnStatus.NONZERO_EXIT,
                f"Modellserver {self.url} antwortete mit HTTP "
                f"{exc.code}",
            )
        reason = exc.reason if isinstance(exc, URLError) else exc
        if isinstance(reason, TimeoutError):
            return (
                TurnStatus.TIMEOUT,
                f"Zeitueberschreitung nach {self.timeout_s:g}s "
                f"({self.url})",
            )
        if isinstance(exc, URLError):
            return (
                TurnStatus.START_ERROR,
                f"Modellserver {self.url} nicht erreichbar: {reason}",
            )
        return (
            TurnStatus.NONZERO_EXIT,
            f"Verbindung zu {self.url} abgebrochen: "
            f"{type(exc).__name__}",
        )

    def _reply(self, raw: bytes, duration_s: float) -> TurnResult:
        try:
            reply = json.loads(raw)
        except ValueError:
            return _failed(
                TurnStatus.NONZERO_EXIT,
                f"Antwort von {self.url} ist kein JSON",
                duration_s,
            )
        problem = _reply_problem(reply)
        if problem:
            return _failed(
                TurnStatus.NONZERO_EXIT,
                f"Antwort von {self.url} verletzt den Vertrag: "
                f"{problem}",
                duration_s,
            )
        usage = reply["usage"]
        prompt = usage["prompt_tokens"]
        output = usage["completion_tokens"]
        return TurnResult(
            status=TurnStatus.OK,
            exit_code=None,
            stdout=reply["choices"][0]["message"]["content"],
            stderr="",
            argv=(),
            duration_s=duration_s,
            usage={
                "input_tokens": prompt,
                "output_tokens": output,
                "cache_read_input_tokens": 0,
                "cache_creation_input_tokens": 0,
                "cost_usd": 0.0,
            },
            usage_event=self._usage_event(
                prompt, output, usage.get("total_tokens")
            ),
        )

    def _usage_event(
        self, prompt: int, output: int, total: int | None
    ) -> UsageEvent:
        """Gemessen, solange eine genannte Gesamtsumme zu den
        Einzelwerten passt; sonst bleiben die Zahlen als ``PARTIAL``."""
        consistent = total is None or total == prompt + output
        return UsageEvent(
            UsageStatus.MEASURED if consistent else UsageStatus.PARTIAL,
            PROVIDER,
            "chat_completion",
            CounterScope.CALL_TOTAL,
            requested_model=self.model,
            observed_at=time.time(),
            tokens=TokenCounts(
                fresh_input=prompt, cache_read=0, cache_creation=0,
                output=output,
            ),
            detail="" if consistent else (
                "total_tokens passt nicht zu prompt_tokens + "
                "completion_tokens"
            ),
        )


def _failed(
    status: TurnStatus, error: str, duration_s: float
) -> TurnResult:
    return TurnResult(
        status=status, exit_code=None, stdout="", stderr="", argv=(),
        duration_s=duration_s, error=error,
    )


_COUNT = {"type": "integer", "minimum": 0}
_REPLY = {
    "type": "object",
    "required": ["choices", "usage"],
    "properties": {
        "choices": {
            "type": "array",
            "minItems": 1,
            "prefixItems": [{
                "type": "object",
                "required": ["message"],
                "properties": {
                    "message": {
                        "type": "object",
                        "required": ["content"],
                        "properties": {"content": {"type": "string"}},
                    },
                },
            }],
        },
        "usage": {
            "type": "object",
            "required": ["prompt_tokens", "completion_tokens"],
            "properties": {
                "prompt_tokens": _COUNT,
                "completion_tokens": _COUNT,
                "total_tokens": _COUNT,
            },
        },
    },
}
# Zähler sind Ganzzahlen im Sinne von Python (``1.0`` zählt nicht).
_REPLY_VALIDATOR = validators.extend(
    Draft202012Validator,
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine(
        "integer", lambda _checker, value: type(value) is int
    ),
)(_REPLY)


def _reply_problem(reply: object) -> str:
    """Erste Vertragsverletzung als Feldpfad, ohne den Wert."""
    errors = sorted(
        _REPLY_VALIDATOR.iter_errors(reply),
        key=lambda e: list(map(str, e.absolute_path)),
    )
    if not errors:
        return ""
    error = errors[0]
    parts = list(map(str, error.absolute_path))
    if error.validator == "required" and isinstance(
        error.instance, dict
    ):
        parts.append(next(
            key for key in error.validator_value
            if key not in error.instance
        ))
    return f"{'.'.join(parts) or '$'}: {error.validator}"
