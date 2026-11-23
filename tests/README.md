# Tests

`make test` führt pytest und ruff aus (rund 4000 Testfälle, auf einem
Laptop etwa 15 Minuten). Die Dateien liegen flach; der Dateiname nennt
den Bereich.

| Bereich | Dateien | Was geprüft wird |
|---|---|---|
| Ablaufformat | `test_fsm.py`, `test_flow_*` | TOML lesen, Muster auflösen, Kanten und Wächter prüfen |
| Ausführer | `test_package_runner*`, `test_runner_*`, `test_usage*` | Ein Lauf mit vorgegebenen Antworten bis zum Halt oder zur Übernahme; Grenzen, Verbrauchsbilanz, Fortsetzen nach Abbruch |
| Übergaben und Antworten | `test_handoff_*`, `test_review_*`, `golden/` | Text jeder Übergabe gegen eine Golden-Datei; Antworten gegen den Vertrag des Ablaufs |
| Adapter | `executors/`, `test_claude_*`, `test_codex_*` | Aufrufzeilen der Agenten-CLIs; Verbrauch aus aufgezeichneten Ausgaben |
| Git und Beads | `deltas/`, `test_finalize*`, `test_beads_*` | Stände einfrieren, vergleichen und per Fast-Forward übernehmen |
| Container | `test_agent_container*`, `test_container_*` | Launcher und Compose ohne Docker; mit Daemon `pytest -m docker` |
| Beispiele | `test_examples_*`, `test_beispiel_*` | `examples/` läuft ohne Agenten durch |
| README und Doku | `test_readme_*`, `test_doku_*`, `readme/` | Die Befehle der README als Shell-Tests im leeren Container (`make readme-check`); Renderer, Links, Zitate |
| Echte Agenten | `live/` | Nur mit `KI_DEV_LIVE=1` (`make live-test`); verbraucht Tokens |
| Anforderungen | `spec/` | `make spec-test`; rote Ergebnisse sind zulässig |

Kein Test schreibt den Wortlaut von README oder Doku fest. Geprüft
wird, was sich prüfen lässt: Befehlsblöcke stammen aus ausgeführten
Skripten, Auszüge aus Dateien des Repos, Zitate des Autors aus
`docs/zitate.toml`; Links und Sprungziele lösen sich auf.
