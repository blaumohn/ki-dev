"""Abbruchsichere, laufgebundene Nachweise eines Bauablaufs."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import tempfile
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import IO, cast

from jsonschema import Draft202012Validator

RECORD_FILE = "record.json"
TURN_HANDOFFS = Path("handoffs", "turns")
REJECTED_ANSWER_LIMIT = 20_000
# Von ki-dev angelegte Sitzung einer Rolle (sessions/<rolle>.json).
_SESSION = Draft202012Validator(
    {
        "type": "object",
        "required": ["executor", "session_id"],
        "additionalProperties": False,
        "properties": {
            "executor": {"type": "string", "pattern": r"\S"},
            "session_id": {"type": "string", "pattern": r"\S"},
        },
    }
)


class RunStoreError(RuntimeError):
    """Persistierte Laufdaten fehlen oder widersprechen sich."""


@dataclass(frozen=True)
class RunStore:
    """Kleine atomare Ablage eines Laufs: Datensatz und Nachweise."""

    root: Path
    run_id: str

    def __post_init__(self) -> None:
        if (
            not self.run_id.strip()
            or Path(self.run_id).name != self.run_id
        ):
            raise ValueError(
                "run_id muss ein einzelner nichtleerer Pfadname sein"
            )

    @property
    def run_dir(self) -> Path:
        return self.root / self.run_id

    @property
    def record_path(self) -> Path:
        """Datensatz des Laufs: Maschinenstände und Laufdaten."""
        return self.run_dir / RECORD_FILE

    @property
    def manifest_path(self) -> Path:
        return self.run_dir / "manifest.json"

    def initialize(self, manifest: dict[str, object]) -> None:
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self._write_once(self.manifest_path, manifest)

    def load_manifest(self) -> dict[str, object]:
        value = self._load_json(self.manifest_path)
        if not isinstance(value, dict):
            raise RunStoreError("manifest.json ist kein JSON-Objekt")
        return value

    def save_record(self, value: object) -> None:
        """Datensatz atomar ersetzen (je Schritt)."""
        replace_json(self.record_path, value)

    def load_record(self) -> object | None:
        """Gespeicherter Datensatz; ``None``, wenn der Lauf fehlt."""
        if not self.record_path.exists():
            return None
        return self._load_json(self.record_path)

    def write_artifact(self, operation_id: str, value: object) -> None:
        path = self.run_dir / "artifacts" / f"{operation_id}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        self._write_once(path, value)

    def load_artifact(self, operation_id: str) -> object | None:
        path = self.run_dir / "artifacts" / f"{operation_id}.json"
        if not path.exists():
            return None
        return self._load_json(path)

    def write_turn_handoff(
        self, operation_id: str, role: str | None, text: str
    ) -> None:
        """Originaltext unverändert ablegen; Änderungen zählen hoch."""
        role_name = role if role is not None else "none"
        for name in (operation_id, role_name):
            if (not name or Path(name).name != name
                    or name in {".", ".."}):
                raise RunStoreError("ungültiger Übergabebezug")
        directory = self.run_dir / TURN_HANDOFFS
        stem = f"{operation_id}-{role_name}"
        encoded = text.encode("utf-8")
        number = 1
        while True:
            suffix = "" if number == 1 else f"-{number}"
            path = directory / f"{stem}{suffix}.md"
            if not path.exists():
                self._write_bytes_once(path, encoded)
                return
            if path.read_bytes() == encoded:
                return
            number += 1

    def artifact_ids(self) -> list[str]:
        """Operations-IDs aller Artefakte, sortiert."""
        return sorted(
            path.stem
            for path in (self.run_dir / "artifacts").glob("*.json")
        )

    def write_rejected_answer(self, answer: str) -> str:
        """Rohantwort begrenzt in einer Datei je Versuch ablegen."""
        path = Path("rejected") / f"{uuid.uuid4().hex}.json"
        self._write_once(
            self.run_dir / path,
            {
                "answer": answer[:REJECTED_ANSWER_LIMIT],
                "truncated": len(answer) > REJECTED_ANSWER_LIMIT,
            },
        )
        return path.as_posix()

    def write_message(self, message_id: str, value: object) -> None:
        path = self.run_dir / "messages" / f"{message_id}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        self._write_once(path, value)

    def write_turn_base(
        self, medium: str, operation_id: str, value: object
    ) -> None:
        """Stand eines Mediums zu Beginn eines Zugs, einmalig."""
        self._write_once(self._turn_base(medium, operation_id), value)

    def load_turn_base(self, medium: str, operation_id: str) -> object:
        path = self._turn_base(medium, operation_id)
        return self._load_json(path) if path.exists() else None

    def _turn_base(self, medium: str, operation_id: str) -> Path:
        if (not operation_id or Path(operation_id).name != operation_id
                or operation_id in {".", ".."}):
            raise RunStoreError("ungültiger Übergabebezug")
        return self.run_dir / f"{medium}-turns" / f"{operation_id}.json"

    def write_handoff(
        self,
        handoff_id: str,
        value: object,
        *,
        directory: str = "handoff",
    ) -> None:
        # Standardpfad für Belege zu Beads-Übernahmen.
        path = self.run_dir / directory / f"{handoff_id}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        self._write_once(path, value)

    def load_messages(self) -> list[dict[str, object]]:
        """Persistierte Review-Nachrichten in Entstehungsreihenfolge.

        Nachrichtendateinamen kodieren Runde und Sequenz
        (``r0002-review-a0000.json``); die Sortierung nach Dateiname
        liefert damit die tatsaechliche zeitliche Reihenfolge.
        """
        directory = self.run_dir / "messages"
        if not directory.exists():
            return []
        messages: list[dict[str, object]] = []
        for path in sorted(directory.glob("*.json")):
            value = self._load_json(path)
            if not isinstance(value, dict):
                raise RunStoreError(
                    f"Nachricht ist kein Objekt: {path}"
                )
            messages.append(cast(dict[str, object], value))
        return messages

    def append_event(self, record: dict[str, object]) -> bool:
        """Zeile an ``events.jsonl`` anhängen, sofern ``line`` neuer
        ist als die letzte; ``False`` heißt: schon geschrieben
        (Wiederholung nach Absturz)."""
        path = self.run_dir / "events.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a+", encoding="utf-8") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            handle.seek(0)
            lines = handle.read().splitlines()
            last = json.loads(lines[-1])["line"] if lines else 0
            if cast(int, record["line"]) <= last:
                return False
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        return True

    def load_events(self) -> list[dict[str, object]]:
        path = self.run_dir / "events.jsonl"
        if not path.exists():
            return []
        return [
            cast(dict[str, object], json.loads(line))
            for line in path.read_text(encoding="utf-8").splitlines()
        ]

    def acquire_writer(self) -> IO[str]:
        """Einziger Schreiber dieses Laufs; frei mit ``close()`` des
        Rückgabewerts (auch beim Prozessende)."""
        self.root.mkdir(parents=True, exist_ok=True)
        handle = (self.root / f".{self.run_id}.lock").open("a")
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            handle.close()
            raise RunStoreError(
                f"Lauf {self.run_id} wird bereits von einem anderen "
                "Aufruf gefahren"
            ) from None
        return handle

    def writer_active(self) -> bool:
        """Ob ein lebender Prozess die Sperre (acquire_writer) hält."""
        path = self.root / f".{self.run_id}.lock"
        if not path.exists():
            return False
        with path.open("r") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
            fcntl.flock(handle, fcntl.LOCK_UN)
        return False

    @contextmanager
    def usage_lock(self):
        """One lock for reservations, results and evidence across
        local runs."""
        self.root.mkdir(parents=True, exist_ok=True)
        with (self.root / ".usage.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def save_session(
        self, role: str, executor: str, session_id: str
    ) -> None:
        """Die von ki-dev angelegte Sitzung einer Rolle; einmal je Lauf,
        damit ``resume`` dieselbe Sitzung fortsetzt."""
        self._write_once(
            self._session_path(role),
            {"executor": executor, "session_id": session_id},
        )

    def load_session(self, role: str, executor: str) -> str | None:
        """Angelegte Sitzung der Rolle; ``None`` vor ihrem ersten
        erfolgreichen Aufruf."""
        path = self._session_path(role)
        return self._read_session(path, role, executor)

    def _read_session(
        self, path: Path, owner: str, executor: str
    ) -> str | None:
        if not path.exists():
            return None
        value = self._load_json(path)
        if (
            not _SESSION.is_valid(value)
            or value["executor"] != executor
        ):
            raise RunStoreError(
                f"Sitzungsnachweis passt nicht zu {owner} "
                f"(executor={executor}): {path}"
            )
        return value["session_id"]

    def _session_path(self, role: str) -> Path:
        if not role or Path(role).name != role or role in {".", ".."}:
            raise RunStoreError("ungueltiger Rollenname")
        return self.run_dir / "sessions" / f"{role}.json"

    def write_usage(self, call_id: str, value: dict) -> None:
        if (not call_id or Path(call_id).name != call_id
                or call_id in {".", ".."}):
            raise RunStoreError("ungueltiger Aufrufbezug")
        digest = hashlib.sha256(_canonical_json(value)).hexdigest()
        self._write_once(
            self.run_dir / "usage" / call_id / f"{digest}.json", value
        )

    def usage_files(self, call_id: str) -> list[Path]:
        return sorted((self.run_dir / "usage" / call_id).glob("*.json"))

    def load_usage(self, call_id: str) -> list[dict]:
        return [self._load_json(p) for p in self.usage_files(call_id)]

    def _write_once(self, path: Path, value: object) -> None:
        self._write_bytes_once(path, _canonical_json(value))

    def _write_bytes_once(self, path: Path, encoded: bytes) -> None:
        if path.exists():
            if path.read_bytes() != encoded:
                raise RunStoreError(
                    "persistierter Eintrag widerspricht Wiederholung: "
                    f"{path}"
                )
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(
            dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
        )
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(encoded)
                handle.flush()
                os.fsync(handle.fileno())
            # Atomic create-if-absent: competing writers must never
            # overwrite an immutable artifact after both passed the
            # existence check.
            try:
                os.link(temporary, path)
            except FileExistsError:
                if path.read_bytes() != encoded:
                    raise RunStoreError(
                        "persistierter Eintrag widerspricht "
                        f"Wiederholung: {path}"
                    ) from None
            directory = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    @staticmethod
    def _load_json(path: Path) -> object:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise RunStoreError(f"Laufnachweis fehlt: {path}") from exc
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise RunStoreError(
                f"ungueltiger Laufnachweis: {path}"
            ) from exc


def replace_json(path: Path, value: object) -> None:
    """``value`` als JSON atomar nach ``path`` schreiben: temporäre
    Datei im selben Verzeichnis, ``fsync``, ``os.replace``. Ein Abbruch
    davor lässt den bisherigen Inhalt stehen."""
    encoded = _canonical_json(value)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _canonical_json(value: object) -> bytes:
    try:
        text = json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
    except (TypeError, ValueError) as exc:
        raise RunStoreError(
            "Laufnachweis ist nicht JSON-serialisierbar"
        ) from exc
    return (text + "\n").encode()
