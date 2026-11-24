"""Operation ``checks``: Korrekturen und Prüfungen eines Projekts
(Vorlauf), Konfiguration in ``[tool.ki-dev.handoff.preflight]``."""

PREFLIGHT = "checks.preflight"
"""Katalogname des Vorlaufs; ``implement.toml`` bindet ihn an
``[op.checks]``."""

FINAL = "checks.final"
"""Katalogname des Schlussvorlaufs mit allen Prüfstufen;
``implement.toml`` bindet ihn an ``[op.final_checks]``."""
