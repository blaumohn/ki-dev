"""Tests fuer den Tokenmessvertrag (ki-dev-ablauf-wu0.2).

Fixtures spiegeln real beobachtete Feldnamen/-beziehungen aus lokalen
Codex-Rollouts und Claude-Sitzungstranskripten wider (Schema per
gezielter Feldnamen-/Zaehlerpruefung verifiziert, nie per Rohinhalt-
Lesen -- siehe usage.py-Moduldoc und
.ki-dev/leitlinien/arbeitsregeln.de.yaml). Die konkreten Werte
in diesen Tests sind erfunden, ihre Struktur/Beziehungen nicht.
"""

from __future__ import annotations

import pytest

from ki_dev.adapter.executors.claude_cli import (
    CLI_VERSION as CLAUDE_CLI_VERSION,
)
from ki_dev.adapter.executors.codex_cli import (
    CLI_VERSION as CODEX_CLI_VERSION,
)
from ki_dev.usage import (
    CounterScope,
    TokenCounts,
    UsageEvent,
    UsageStatus,
    normalize_claude_cli_result,
    normalize_codex_turn_usage,
)


class TestTokenCounts:
    def test_total_sums_all_four_categories(self):
        counts = TokenCounts(
            fresh_input=10, cache_read=5, cache_creation=3, output=20
        )
        assert counts.total == 38

    def test_reasoning_output_may_equal_output(self):
        TokenCounts(
            fresh_input=1,
            cache_read=0,
            cache_creation=0,
            output=10,
            reasoning_output=10,
        )

    def test_reasoning_output_beyond_output_rejected(self):
        with pytest.raises(ValueError, match="reasoning_output"):
            TokenCounts(
                fresh_input=1,
                cache_read=0,
                cache_creation=0,
                output=10,
                reasoning_output=11,
            )

    def test_negative_category_rejected(self):
        with pytest.raises(ValueError):
            TokenCounts(
                fresh_input=-1, cache_read=0, cache_creation=0, output=0
            )

    def test_ephemeral_sub_categories_must_sum_to_cache_creation(self):
        TokenCounts(
            fresh_input=0,
            cache_read=0,
            cache_creation=12,
            output=0,
            cache_creation_ephemeral_5m=7,
            cache_creation_ephemeral_1h=5,
        )
        with pytest.raises(ValueError, match="ephemere"):
            TokenCounts(
                fresh_input=0,
                cache_read=0,
                cache_creation=12,
                output=0,
                cache_creation_ephemeral_5m=7,
                cache_creation_ephemeral_1h=6,
            )

    def test_ephemeral_sub_categories_only_together(self):
        with pytest.raises(ValueError, match="gemeinsam"):
            TokenCounts(
                fresh_input=0,
                cache_read=0,
                cache_creation=7,
                output=0,
                cache_creation_ephemeral_5m=7,
            )


class TestUsageEvent:
    def test_measured_requires_tokens(self):
        with pytest.raises(ValueError, match="tokens"):
            UsageEvent(
                UsageStatus.MEASURED,
                "claude",
                "cli_result",
                CounterScope.PER_REQUEST,
            )

    def test_unavailable_forbids_tokens(self):
        tokens = TokenCounts(0, 0, 0, 0)
        with pytest.raises(ValueError, match="tokens"):
            UsageEvent(
                UsageStatus.UNAVAILABLE,
                "claude",
                "cli_result",
                CounterScope.PER_REQUEST,
                tokens=tokens,
            )

    def test_empty_provider_rejected(self):
        with pytest.raises(ValueError, match="provider"):
            UsageEvent(
                UsageStatus.UNAVAILABLE,
                "",
                "cli_result",
                CounterScope.PER_REQUEST,
            )


class TestClaudeCliResult:
    """Flacher Vertrag von ``claude -p``, Summe über alle
    "result"-Ereignisse (siehe
    executors/claude_usage.py:_claude_usage)."""

    def _usage(self, **overrides):
        value = {
            "input_tokens": 10,
            "output_tokens": 20,
            "cache_read_input_tokens": 500,
            "cache_creation_input_tokens": 30,
        }
        value.update(overrides)
        return value

    def test_valid_usage_is_measured(self):
        event = normalize_claude_cli_result(
            self._usage(),
            cli_version=CLAUDE_CLI_VERSION,
            session_id="s1",
        )
        assert event.status is UsageStatus.MEASURED
        assert event.provider == "claude"
        assert event.source == "cli_result"
        # Ein CLI-Aufruf kann intern mehrere Modell-Requests umfassen
        # (Werkzeugnutzung); usage ist deren Summe.
        assert event.counter_scope is CounterScope.CALL_TOTAL
        assert event.tokens == TokenCounts(10, 500, 30, 20)
        assert event.cli_version == CLAUDE_CLI_VERSION
        assert event.session_id == "s1"

    def test_missing_cli_version_is_partial_not_measured(self):
        event = normalize_claude_cli_result(self._usage())
        assert event.status is UsageStatus.PARTIAL
        assert event.tokens == TokenCounts(10, 500, 30, 20)
        assert "cli_version" in event.detail

    @pytest.mark.parametrize(
        "cli_version", [CLAUDE_CLI_VERSION, None]
    )
    def test_incomplete_is_partial_with_detail(self, cli_version):
        event = normalize_claude_cli_result(
            self._usage(),
            cli_version=cli_version,
            incomplete="nur ein Teil",
        )
        assert event.status is UsageStatus.PARTIAL
        assert event.tokens == TokenCounts(10, 500, 30, 20)
        if cli_version:
            assert event.detail == "nur ein Teil"
        else:
            assert event.detail.startswith("nur ein Teil; ")
            assert "cli_version" in event.detail

    def test_incomplete_keeps_invalid_usage_unavailable(self):
        event = normalize_claude_cli_result(
            None, incomplete="nur ein Teil"
        )
        assert event.status is UsageStatus.UNAVAILABLE

    def test_missing_usage_is_unavailable(self):
        event = normalize_claude_cli_result(None)
        assert event.status is UsageStatus.UNAVAILABLE
        assert event.tokens is None

    @pytest.mark.parametrize(
        "overrides",
        [
            {"input_tokens": None},
            {"output_tokens": -1},
            {"cache_read_input_tokens": "500"},
        ],
    )
    def test_invalid_field_is_unavailable(self, overrides):
        event = normalize_claude_cli_result(self._usage(**overrides))
        assert event.status is UsageStatus.UNAVAILABLE
        assert event.detail


class TestCodexTurnUsage:
    """``codex exec --json``, ``turn.completed``-Ereignis (siehe
    executors/metering.py:codex_result). ``input_tokens`` ist
    inklusive Cache -- empirisch an echten Rollouts bestaetigt."""

    def test_valid_usage_subtracts_cache_from_input(self):
        event = normalize_codex_turn_usage(
            {
                "input_tokens": 100,
                "cached_input_tokens": 40,
                "output_tokens": 15,
            },
            cli_version=CODEX_CLI_VERSION,
        )
        assert event.status is UsageStatus.MEASURED
        # Ein Turn kann intern mehrere Modell-Requests umfassen
        # (Werkzeugnutzung); turn.completed ist deren Summe.
        assert event.counter_scope is CounterScope.CALL_TOTAL
        assert event.tokens.fresh_input == 60
        assert event.tokens.cache_read == 40
        assert event.tokens.output == 15

    def test_missing_cli_version_is_partial_not_measured(self):
        event = normalize_codex_turn_usage(
            {
                "input_tokens": 100,
                "cached_input_tokens": 40,
                "output_tokens": 15,
            }
        )
        assert event.status is UsageStatus.PARTIAL
        assert event.tokens.fresh_input == 60

    def test_cache_greater_than_input_is_unavailable(self):
        event = normalize_codex_turn_usage(
            {
                "input_tokens": 10,
                "cached_input_tokens": 40,
                "output_tokens": 15,
            }
        )
        assert event.status is UsageStatus.UNAVAILABLE


class TestNachreviewDf44275:
    """Regressionstests zu den sechs Befunden aus dem Nachreview von
    df44275 (siehe Beads ki-dev-ablauf-wu0.2, zweiter Nachreview)."""

    def test_unrecognized_version_string_is_partial_not_measured(self):
        """[P2] Ein beliebiger nichtleerer String (z. B. ein Tippfehler)
        ist kein gueltiger Versionsnachweis."""
        event = normalize_codex_turn_usage(
            {
                "input_tokens": 100,
                "cached_input_tokens": 40,
                "output_tokens": 15,
            },
            cli_version="unrecognized-version",
        )
        assert event.status is UsageStatus.PARTIAL
        assert "unterstuetzte Version" in event.detail
        assert "unrecognized-version" not in event.detail

    def test_well_formed_but_unsupported_version_is_partial(self):
        """[P2] Ein plausibel geformter, aber nicht lokal verifizierter
        Versionswert (z. B. eine erfundene zukuenftige Version) ist
        kein implizit gueltiger Messwert -- ein Formatmuster allein
        reicht nicht."""
        event = normalize_codex_turn_usage(
            {
                "input_tokens": 100,
                "cached_input_tokens": 40,
                "output_tokens": 15,
            },
            cli_version="999.999.999",
        )
        assert event.status is UsageStatus.PARTIAL
        assert "unterstuetzte Version" in event.detail

    def test_non_string_version_does_not_crash(self):
        """[P2] Ein JSON-Zahlenwert statt eines Strings (z. B.
        "version": 123 in einer Sitzungszeile) darf keinen
        ungefangenen TypeError verursachen."""
        event = normalize_codex_turn_usage(
            {
                "input_tokens": 100,
                "cached_input_tokens": 40,
                "output_tokens": 15,
            },
            cli_version=123,  # type: ignore[arg-type]
        )
        assert event.status is UsageStatus.PARTIAL
