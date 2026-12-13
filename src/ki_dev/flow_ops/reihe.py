"""Paketwahl, Veröffentlichung, Stichprobe und Übergaben des Musters
reihe."""

import json
import random
from collections.abc import Mapping
from functools import partial
from pathlib import Path

from ki_dev.flow.binding import OperationSpec, validate
from ki_dev.flow.model import Flow, FlowError
from ki_dev.handoff.package import Call, EventOps
from ki_dev.handoff.package_functions import Context
from ki_dev.ops.context.blocks import BLOCKS, FIELDS
from ki_dev.ops.context.turn_input import MissingTurnData, TurnInput
from ki_dev.run_store import replace_json
from ki_dev.runner.limits import COUNT
from ki_dev.runner.protocol import RunModel
from ki_dev.runner.turns import Plug

_TEXT = {"type": "string", "pattern": r"\S"}
_TAKE_PARAMS = {
    "type": "object",
    "required": ["pakete", "auftrag", "versuche", "inline_chars"],
    "properties": {
        "pakete": _TEXT, "auftrag": _TEXT, "versuche": COUNT,
        "inline_chars": COUNT,
    },
}
_SAMPLE_PARAMS = {
    "type": "object", "required": ["n"], "properties": {"n": COUNT},
}
_SKIPPED = {"type": "object", "additionalProperties": _TEXT}
_FINDINGS = {
    "type": "array",
    "items": {
        "type": "object", "required": ["package", "reason"],
        "properties": {"package": _TEXT, "reason": _TEXT},
    },
}
_PACKAGES = {"type": "array", "items": _TEXT}
_OBJECT = {"type": "object"}
_RESULTS = Path("results")


def package_ops(flow: Flow) -> EventOps:
    binding = flow.bindings.get("pruefen")
    label = f"{flow.name}.toml: op.pruefen"
    if binding is None:
        raise FlowError(f"{label}: Bindung der Paketprüfung fehlt")
    if (
        "." in binding.do or binding.input != ("package", "answer")
        or binding.output != "check"
        or set(binding.emitted) != {"passed", "rejected"}
    ):
        raise FlowError(
            f"{label}: Paketfunktion mit input package, answer, "
            "output check und Ereignissen passed, rejected erwartet"
        )
    return SeriesOps(flow, model=SeriesModel)


class SeriesOps(EventOps):
    def catalog(self, _call: Call) -> Mapping[str, OperationSpec]:
        workdir = Path.cwd()
        return {
            "series.publish": OperationSpec(
                partial(_publish, workdir), _args(_TEXT, {}), _OBJECT,
            ),
            "series.discard": OperationSpec(
                partial(_discard, workdir), _args(_FINDINGS), _OBJECT,
            ),
            "series.merge": OperationSpec(
                partial(_merge, workdir),
                _args(_PACKAGES, _SKIPPED, _FINDINGS), _OBJECT,
                input_defaults={
                    "skipped": dict, "accepted_sample_rejection": list,
                },
            ),
        }


class SeriesModel(RunModel):
    def attempts_left(self) -> bool:
        next_attempt = self.data["failed_attempts"] + 1
        return next_attempt < self.data["attempt_limit"]

    def remember_rejection(self) -> None:
        validate(
            self.data["check"],
            {
                "type": "object",
                "required": ["meldung"],
                "properties": {"meldung": _TEXT},
            },
            "op.pruefen.output", property_paths=True,
        )
        self.data["failed_attempts"] += 1
        self.data["check_message"] = self.data["check"]["meldung"]

    def reset_attempts(self) -> None:
        self.data["failed_attempts"] = 0

    def note_exhausted(self) -> None:
        self.halt_reason = (
            f"{self.data['package']}: {self.data['check_message']}"
        )

    def skip_package(self) -> None:
        package = self.data["package"]
        self.data["skipped"][package] = self.data["check_message"]

    def clear_check_message(self) -> None:
        self.data.pop("check_message", None)

    def note_sample_rejection(self) -> None:
        findings = self.data["findings"]
        _check_findings_drawn(findings, self.data["sample"])
        self.data["sample_rejection"] = findings
        self.halt_reason = "Stichprobe abgelehnt: " + "; ".join(
            _rejected_pairs(self.data)
        )

    def accept_sample_rejection(self) -> None:
        self.data["accepted_sample_rejection"] = (
            self.data["sample_rejection"]
        )


def _rejected_pairs(data: Mapping) -> list[str]:
    """Abgelehnte Paare aus Paket und Ergebnis mit ihrem Grund."""
    results = {
        pair["package"]: pair["result"] for pair in data["sample"]
    }
    return [
        f"{item['package']} → {results[item['package']]}: "
        f"{item['reason']}"
        for item in data["sample_rejection"]
    ]


def _check_findings_drawn(findings: list, sample: list) -> None:
    """Die Review darf nur gezogene Pakete ablehnen."""
    drawn = {pair["package"] for pair in sample}
    for index, item in enumerate(findings):
        if item["package"] not in drawn:
            raise ValueError(
                f"review.findings.{index}.package: "
                "Paket gehört nicht zur Stichprobe"
            )


def take(ctx: Context) -> dict:
    """Nächstes offenes Paket wählen und Texte für den Turn lesen."""
    validate(
        ctx.params, _TAKE_PARAMS, "op.take.params", property_paths=True,
    )
    packages = package_paths(ctx.workdir, ctx.params["pakete"])
    current = next(
        (path for path in packages
         if path not in ctx.inputs["skipped"]
         and not result_path(ctx.workdir, path).is_file()),
        None,
    )
    assignment = _work_path(ctx.workdir, ctx.params["auftrag"])
    package_text = assignment_text = None
    if current is not None:
        if not (ctx.workdir / assignment).is_file():
            raise ValueError("op.take.params.auftrag: Datei fehlt")
        limit = int(ctx.params["inline_chars"])
        package_text = _inline_text(ctx.workdir, Path(current), limit)
        assignment_text = _inline_text(ctx.workdir, assignment, limit)
    return {
        "event": "selected" if current is not None else "exhausted",
        "package": current,
        "assignment": assignment.as_posix(),
        "package_text": package_text,
        "assignment_text": assignment_text,
        "attempt_limit": ctx.params["versuche"],
        "packages": packages if current is None else [],
    }


def _inline_text(workdir: Path, path: Path, limit: int) -> str:
    remaining = limit + 1
    chunks = []
    source = workdir / path
    try:
        with source.open(encoding="utf-8", newline="") as file:
            while remaining and (
                chunk := file.read(min(8192, remaining))
            ):
                chunks.append(chunk)
                remaining -= len(chunk)
    except UnicodeDecodeError as exc:
        raise ValueError(f"{path}: kein gültiges UTF-8") from exc
    if remaining == 0:
        raise ValueError(
            f"{path}: mehr als {limit} Zeichen (inline_chars)"
        )
    return "".join(chunks)


def sample(ctx: Context) -> dict:
    """n zufällige Paare aus Paket und veröffentlichtem Ergebnis ziehen.

    Hat die Reihe weniger Ergebnisse als n, prüft die Review alle;
    ohne Ergebnis (alle Pakete übersprungen) folgt ``empty``."""
    validate(
        ctx.params, _SAMPLE_PARAMS, "op.sample.params",
        property_paths=True,
    )
    skipped = ctx.inputs["skipped"]
    pool = [p for p in ctx.inputs["packages"] if p not in skipped]
    if not pool:
        return {"event": "empty", "sample": []}
    chosen = random.sample(pool, min(ctx.params["n"], len(pool)))
    return {
        "event": "drawn",
        "sample": [
            {
                "package": package,
                "result": result_path(ctx.workdir, package)
                .relative_to(ctx.workdir).as_posix(),
            }
            for package in sorted(chosen)
        ],
    }


def package_paths(workdir: Path, pattern: str) -> list[str]:
    _work_path(workdir, pattern)
    paths = (
        path.relative_to(workdir)
        for path in workdir.glob(pattern) if path.is_file()
    )
    return sorted(
        _work_path(workdir, path).as_posix()
        for path in paths if not path.is_relative_to(_RESULTS)
    )


def _work_path(workdir: Path, value: str | Path) -> Path:
    path = Path(value)
    inside = (workdir / path).resolve().is_relative_to(workdir)
    if (
        path.is_absolute() or ".." in path.parts
        or not inside
    ):
        raise ValueError("reihe: Pfad muss im Arbeitsordner liegen")
    return path


def result_path(workdir: Path, package: str) -> Path:
    relative = _work_path(workdir, package)
    output = _work_path(
        workdir, _RESULTS / "accepted" / relative.parent
        / f"{relative.name}.json",
    )
    return workdir / output


def _publish(workdir: Path, package: str, answer: object) -> dict:
    replace_json(result_path(workdir, package), answer)
    return {}


def _discard(workdir: Path, findings: list) -> dict:
    # Die Operation ist wiederholbar: nach einem Abbruch fehlen bereits
    # verworfene Ergebnisse.
    for package in {item["package"] for item in findings}:
        result_path(workdir, package).unlink(missing_ok=True)
    return {}


def _merge(
    workdir: Path, packages: list[str], skipped: dict,
    accepted_rejection: list,
) -> dict:
    summary = {
        "results": {
            package: _read_result(workdir, package)
            for package in packages if package not in skipped
        },
        "skipped": skipped,
        "accepted_sample_rejection": accepted_rejection,
    }
    destination = _work_path(workdir, _RESULTS / "summary.json")
    replace_json(workdir / destination, summary)
    return {}


def _read_result(workdir: Path, package: str) -> object:
    path = result_path(workdir, package)
    return json.loads(path.read_text(encoding="utf-8"))


def _args(*items: dict) -> dict:
    return {
        "type": "array", "prefixItems": items,
        "minItems": len(items), "maxItems": len(items),
    }


def _check_feedback(turn: TurnInput) -> tuple[str, ...]:
    message = turn.data.get("check_message")
    return ("", f"Prüfmeldung: {message}") if message else ()


def _sample_pairs(turn: TurnInput) -> tuple[str, ...]:
    return ("", "Stichprobe (Paket → Ergebnis):", *(
        f"- {pair['package']} → {pair['result']}"
        for pair in turn.data["sample"]
    ))


def _sample_rejection(turn: TurnInput) -> str:
    return "\n".join(f"- {line}" for line in _rejected_pairs(turn.data))


def _turn_text(name: str, turn: TurnInput) -> object:
    if name not in turn.data:
        raise MissingTurnData(name)
    return turn.data[name]


PLUG = Plug(
    {
        **FIELDS,
        "package": lambda turn: turn.data["package"],
        "assignment": lambda turn: turn.data["assignment"],
        "package_text": partial(_turn_text, "package_text"),
        "assignment_text": partial(_turn_text, "assignment_text"),
        "check_message": lambda turn: turn.data["check_message"],
        "sample_rejection": _sample_rejection,
    },
    {
        **BLOCKS, "check_feedback": _check_feedback,
        "sample_pairs": _sample_pairs,
    },
)
