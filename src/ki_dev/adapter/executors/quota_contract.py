"""Vertrag des Fuenfstundenkontingents: Herkunft und Messwert.

Der Adapter misst nur; Freigabe oder Halt entscheidet der Waechter
``within_limits`` der Lauf-Maschine (``runner.limits.limit_reasons``).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum


class QuotaStatus(StrEnum):
    """Herkunft eines Fuenfstundenkontingent-Messwerts.

    Anders als ``ContextStatus`` gibt es hier keinen Status, der einen
    Aufruf freigibt, ausser einem tatsaechlichen Messwert unter der
    Grenze: fuer das Kontokontingent gibt es keine sichere Annahme
    "klein/unbekannt = ok" wie bei einem kurzen Sitzungskontext.
    ``UNSUPPORTED`` heisst deshalb hier nicht "kein Blocker", sondern
    "dieser Executor liefert (noch) keinen Nachweis" -- die
    Orchestrierung haelt in beiden Fehlerfaellen an (ki-dev-ablauf-hju).

    ``ACCOUNT`` ist der Wert einer anderen Sitzung desselben Kontos
    mit Messzeit (``measured_at``); der Adapter liefert ihn nur, wo er
    sonst ``PENDING`` meldete. Sein Hoechstalter prueft der Lauf
    (``claude_quota_max_age_s``).

    ``PENDING`` heisst ungemessen: Der Adapter misst erst mit der
    Antwort eines Aufrufs und hat noch keinen aktuellen Wert
    (claude-cli: kein ``rate_limit_event`` dieser Sitzung im Fenster
    und kein frischer kontoweiter Wert; codex-cli: neue Sitzung oder
    veralteter Kontowert). Ob dieser Aufruf ungemessen laeuft oder
    haelt, entscheidet die Richtlinie ``unmeasured_quota`` des Laufs.
    Ein Adapter ohne diese Faehigkeit liefert ``PENDING`` nie.
    """

    MEASURED = "measured"
    ACCOUNT = "account"
    PENDING = "pending"
    UNSUPPORTED = "unsupported"
    UNAVAILABLE = "unavailable"


_VALUED = (QuotaStatus.MEASURED, QuotaStatus.ACCOUNT)


@dataclass(frozen=True)
class QuotaMeasurement:
    """Kontobezogener Fuenfstundenkontingent-Messwert eines Executors.

    ``used_percent`` ist der Anteil des rollierenden
    Fuenfstundenfensters, den das Konto laut Executor bereits
    verbraucht hat (0..100), nicht ein aus Tokenzahlen geschaetzter
    Wert. ``resets_at`` (Unix-Sekunden) identifiziert das Fenster
    dieses Messwerts und macht einen Fensterrollover erkennbar (siehe
    ``runner.quota_baseline.QuotaBaseline``). Nur ``MEASURED`` und
    ``ACCOUNT`` tragen beide Felder, nur ``ACCOUNT`` zusaetzlich
    ``measured_at`` (Unix-Sekunden). Ein veralteter Messwert
    (``resets_at`` in der Vergangenheit) zaehlt nicht als ``MEASURED``
    mit ``0``, sondern als ``PENDING``: gemessen wird wieder mit der
    naechsten Antwort (siehe Adapterimplementierung).
    """

    status: QuotaStatus
    used_percent: float | None = None
    resets_at: int | None = None
    detail: str = ""
    measured_at: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.status, QuotaStatus):
            raise TypeError(
                "QuotaMeasurement.status muss ein QuotaStatus sein"
            )
        if self.status in _VALUED:
            self._check_value()
        else:
            for name in ("used_percent", "resets_at"):
                if getattr(self, name) is not None:
                    raise ValueError(
                        f"QuotaMeasurement.{name} ist nur bei "
                        "MEASURED oder ACCOUNT erlaubt"
                    )
        if self.status is QuotaStatus.ACCOUNT:
            stamp = self.measured_at
            if type(stamp) is not int or stamp < 0:
                raise ValueError(
                    "QuotaMeasurement.measured_at muss bei ACCOUNT "
                    "eine nicht negative Ganzzahl sein"
                )
        elif self.measured_at is not None:
            raise ValueError(
                "QuotaMeasurement.measured_at ist nur bei ACCOUNT "
                "erlaubt"
            )

    def _check_value(self) -> None:
        if (
            type(self.used_percent) not in (int, float)
            or not math.isfinite(self.used_percent)
            or self.used_percent < 0
        ):
            raise ValueError(
                "QuotaMeasurement.used_percent muss bei "
                f"{self.status.name} eine nicht negative, endliche "
                "Zahl sein"
            )
        if type(self.resets_at) is not int:
            raise ValueError(
                "QuotaMeasurement.resets_at muss bei "
                f"{self.status.name} eine Ganzzahl sein"
            )
