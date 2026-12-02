"""Adapter ``openai-http``: eine Übergabe ist ein Modellaufruf ohne
Sitzung.

Der Prompt geht als einzige Nachricht an den Modellserver, ein
Antwortschema als ``response_format``. Arbeitsverzeichnis, Zugriff
und Container gelten nicht: das Modell hat weder Werkzeuge noch
Dateizugriff und liefert sein Ergebnis allein in den Antwortfeldern.
Die Antwort prüft der Aufrufer wie bei jedem anderen Executor."""

from __future__ import annotations

from dataclasses import dataclass

from ki_dev.adapter.contract import AgentTurnError, TurnPrompt
from ki_dev.adapter.executors import ExecutorSpec
from ki_dev.adapter.executors.contract import TurnResult
from ki_dev.adapter.executors.openai_http import OpenAIHttpAdapter


@dataclass
class ChatCompletion:
    """Bearbeitet jede Übergabe mit einer eigenen Chat-Completion; das
    Ergebnis bleibt für die Verbrauchsbuchung in ``last_result``."""

    spec: ExecutorSpec
    locks_subagents = False
    client: OpenAIHttpAdapter
    last_result: TurnResult | None = None

    def ask(self, request: TurnPrompt) -> str:
        self.last_result = None
        result = self.client.complete(
            request.prompt, request.output_schema
        )
        self.last_result = result
        if not result.ok:
            raise AgentTurnError(result)
        return result.stdout
