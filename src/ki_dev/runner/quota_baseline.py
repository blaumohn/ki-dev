"""Persistierte Kontingent-Basislinie je Rolle und Fenster."""

from __future__ import annotations

import fcntl
import json
import os
import tempfile
from pathlib import Path

from ki_dev.run_store import RunStore, RunStoreError

RESETS_AT_JITTER_S = 60
"""Schwankung von ``resets_at`` innerhalb eines Fensters: Codex meldet
dasselbe Fensterende um Sekunden versetzt (gemessen in lokalen
Sitzungen: meist 1 s, selten bis 43 s, in beide Richtungen). Ein
echter Rollover liegt Stunden später."""


class QuotaBaseline:
    """Rollengebundene Basislinie fuer das Aufgaben-Delta-Budget
    (ki-dev-ablauf-dqv).

    Anders als ``CallLedger`` ist dieser Zustand bewusst veraenderlich:
    eine neue Fensterrunde (anderes ``resets_at``) ersetzt die alte
    Basislinie, statt sie wie einen unveraenderlichen Nachweis
    abzulehnen -- das Kontingent hat sich real erneuert, ein neues
    Delta-Budget pro Fenster ist beabsichtigt, kein Bug. Die Datei
    liegt unter ``<run>/quota/<role>.json``, an ``run_dir`` und damit
    an genau diese Aufgabe gebunden (ein ``run_id`` steht durchgehend
    fuer eine Aufgabe); sie ueberlebt Resume und Prozessneustart
    unveraendert, solange das Fenster dasselbe bleibt.
    """

    def __init__(self, store: RunStore) -> None:
        self.store = store

    def delta_percent(
        self, role: str, used_percent: float, resets_at: int
    ) -> float:
        """Beobachtetes kontoweites Wachstum seit Baseline dieser
        Rolle; setzt bei erster Messung oder einem echten
        Fensterrollover neu auf ``0`` zurueck. Konservatives
        Pausesignal, keine exakte Zurechnung: paralleler fremder
        Verbrauch auf demselben Konto zaehlt mit.

        Ein echter Rollover erhoeht ``resets_at`` immer (das naechste
        Fensterende liegt spaeter als das vorige); ein ``resets_at``
        *unter* der gespeicherten Basislinie ist kein legitimer neuer
        Fensterstand, sondern ein widerspruechlicher Messwert (z. B.
        eine veraltete, zwischenzeitlich ueberholte lokale Ablage).
        Ein solcher Widerspruch wird gemeldet, nicht als stiller Reset
        uebernommen (Leitlinie 'Fallbacks verdecken keine Fehler',
        ki-dev-ablauf-dqv-Nachreview). Abweichungen bis
        :data:`RESETS_AT_JITTER_S` sind dasselbe Fenster; die Basislinie
        folgt ihnen, damit sich Drift nicht aufsummiert."""
        if not role or Path(role).name != role:
            raise ValueError("ungueltige Rollenbezeichnung")
        directory = self.store.run_dir / "quota"
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{role}.json"
        with (directory / f".{role}.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            baseline = self._read(path)
            drift = (
                None
                if baseline is None
                else resets_at - baseline["resets_at"]
            )
            if drift is None or drift > RESETS_AT_JITTER_S:
                self._replace(
                    path,
                    {
                        "used_percent": used_percent,
                        "resets_at": resets_at,
                    },
                )
                return 0.0
            if drift < -RESETS_AT_JITTER_S:
                raise RunStoreError(
                    f"widerspruechliche Kontingent-Basislinie fuer "
                    f"Rolle {role!r}: resets_at ging von "
                    f"{baseline['resets_at']} auf {resets_at} zurueck"
                )
            if drift:
                self._replace(
                    path, {**baseline, "resets_at": resets_at}
                )
            return used_percent - baseline["used_percent"]

    def _read(self, path: Path) -> dict[str, object] | None:
        if not path.exists():
            return None
        baseline = self.store._load_json(path)
        if (
            not isinstance(baseline, dict)
            or type(baseline.get("used_percent")) not in (int, float)
            or type(baseline.get("resets_at")) is not int
        ):
            raise RunStoreError(
                f"ungueltige Kontingent-Basislinie: {path}"
            )
        return baseline

    @staticmethod
    def _replace(path: Path, value: dict[str, object]) -> None:
        encoded = json.dumps(value, sort_keys=True).encode() + b"\n"
        descriptor, temporary = tempfile.mkstemp(
            dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
        )
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(encoded)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
